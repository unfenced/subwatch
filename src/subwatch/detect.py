"""Group receipts into subscriptions and work out when each one charges next."""
from __future__ import annotations

import calendar
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from .config import Config
from .emailparse import Receipt
from .services import PROCESSOR_BRANDS, known
from .textparse import PERIOD_DAYS

MONTHS_IN = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12}
PERIOD_LABEL = {"weekly": "week", "monthly": "month", "quarterly": "3 months", "semiannual": "6 months", "annual": "year"}

# Status values, in the order the report shows them
ACTIVE, TRIAL, DUE, MISSED, POSSIBLE, MANUAL = "active", "trial", "due", "missed", "possible", "manual"


@dataclass
class Subscription:
    key: str
    name: str
    status: str
    amount: float | None = None
    currency: str | None = None
    period: str | None = None
    period_source: str = ""
    last_charge: date | None = None
    next_date: date | None = None
    cancel_url: str | None = None
    receipts: list[Receipt] = field(default_factory=list)

    @property
    def monthly_cost(self) -> float | None:
        if not self.amount or not self.period:
            return None
        if self.period == "weekly":
            return self.amount * 52 / 12
        return self.amount / MONTHS_IN[self.period]


def add_period(d: date, period: str, times: int = 1) -> date:
    if period == "weekly":
        return d + timedelta(days=7 * times)
    months = d.month - 1 + MONTHS_IN[period] * times
    y, m = d.year + months // 12, months % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def classify_gap(days: float) -> str | None:
    for period, (lo, hi) in {
        "weekly": (5, 9), "monthly": (25, 36), "quarterly": (80, 100),
        "semiannual": (170, 195), "annual": (330, 400),
    }.items():
        if lo <= days <= hi:
            return period
    return None


def _grace(period: str) -> timedelta:
    return timedelta(days=max(7, round(PERIOD_DAYS[period] * 0.15)))


def _dedupe_charges(charges: list[Receipt]) -> list[Receipt]:
    """An invoice and a receipt for the same charge often arrive within a day or two."""
    out: list[Receipt] = []
    for r in charges:
        if out and (r.sent - out[-1].sent).days <= 3:
            out[-1] = r
        else:
            out.append(r)
    return out


def _excluded(r: Receipt, cfg: Config) -> bool:
    if any(r.domain.endswith(s) or s in r.sender_addr for s in cfg.exclude_senders):
        return True
    subj = r.subject.lower()
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", subj) for w in cfg.exclude_subject_words)


def build_subscription(
    key: str, receipts: list[Receipt], today: date, forced_period: str | None = None
) -> Subscription | None:
    rs = sorted(receipts, key=lambda r: r.sent)
    charges = _dedupe_charges([r for r in rs if r.is_charge])
    subscriptionish = any(r.subscriptionish for r in rs)
    latest_info = rs[-1]
    domain = latest_info.domain
    brand = domain.split(".")[0]
    info = known(domain)

    name = latest_info.merchant
    cancel_url = info[1] if info and brand not in PROCESSOR_BRANDS else None
    last = charges[-1] if charges else None
    # Price: the last charge, else what a renewal notice says it will cost.
    priced = last or next((r for r in reversed(rs) if r.amount), None)
    sub = Subscription(
        key=key, name=name, status=POSSIBLE, receipts=rs, cancel_url=cancel_url,
        amount=priced.amount if priced else None,
        currency=priced.currency if priced else None,
        last_charge=last.sent if last else None,
    )

    # Shopping, not a subscription: several charges with very different amounts and no
    # subscription wording or renewal dates anywhere.
    amounts = [c.amount for c in charges if c.amount]
    has_dates = any(r.renewal_date or r.trial_end for r in rs)
    if len(amounts) >= 2 and min(amounts) / max(amounts) < 0.5 and not subscriptionish and not has_dates:
        return None

    # --- billing period: from your config, else the gaps between charges, else the renewal date,
    # else the wording
    if forced_period:
        sub.period, sub.period_source = forced_period, "your config"
    elif len(charges) >= 2:
        gaps = [(b.sent - a.sent).days for a, b in zip(charges, charges[1:])]
        sub.period = classify_gap(median(gaps))
        if sub.period:
            sub.period_source = f"{len(charges)} charges"
    if not sub.period:
        for r in reversed(rs):
            if r.renewal_date and r.is_charge:
                sub.period = classify_gap((r.renewal_date - r.sent).days)
                if sub.period:
                    sub.period_source = "renewal date in email"
                    break
    if not sub.period:
        hints = [r.period for r in rs if r.period]
        if hints:
            sub.period = max(set(hints), key=hints.count)
            sub.period_source = "email wording"

    # --- trial that hasn't turned into a charge yet
    trials = [r for r in rs if r.trial_end]
    if trials:
        t = trials[-1]
        if t.trial_end >= today and (last is None or last.sent <= t.sent):
            sub.status, sub.next_date = TRIAL, t.trial_end
            return sub

    # --- next charge
    explicit = next((r.renewal_date for r in reversed(rs) if r.renewal_date), None)
    if explicit and explicit >= today:
        sub.status, sub.next_date = ACTIVE, explicit
        return sub
    if last and sub.period:
        nxt = add_period(last.sent, sub.period)
        if explicit and explicit > last.sent:
            nxt = explicit
        if nxt >= today:
            sub.status, sub.next_date = ACTIVE, nxt
        elif nxt + _grace(sub.period) >= today:
            sub.status, sub.next_date = DUE, nxt
        else:
            sub.status, sub.next_date = MISSED, nxt
        return sub

    # One receipt and nothing saying how often: only worth showing if it reads like a subscription.
    if not (subscriptionish or brand in PROCESSOR_BRANDS):
        return None
    return sub


def detect(receipts: list[Receipt], cfg: Config, today: date | None = None) -> list[Subscription]:
    today = today or date.today()
    since = add_period(today, "monthly", -cfg.lookback_months)
    groups: dict[str, list[Receipt]] = defaultdict(list)
    seen: set[str] = set()
    for r in receipts:
        if r.msg_id in seen or r.sent < since or _excluded(r, cfg):
            continue
        seen.add(r.msg_id)
        groups[r.key].append(r)

    subs: list[Subscription] = []
    for key, rs in groups.items():
        ov = cfg.override_for(key, rs[-1].merchant)
        if ov.get("ignore"):
            continue
        sub = build_subscription(key, rs, today, forced_period=ov.get("period"))
        if sub is None:
            continue
        sub.name = ov.get("name", sub.name)
        sub.cancel_url = ov.get("cancel_url", sub.cancel_url)
        subs.append(sub)

    subs.extend(_manual(cfg, today))
    return sorted(subs, key=lambda s: (s.next_date or date.max, s.name.lower()))


def _manual(cfg: Config, today: date) -> list[Subscription]:
    out = []
    for m in cfg.manual:
        nxt = m.get("next")
        period = m.get("period")
        if isinstance(nxt, str):
            nxt = date.fromisoformat(nxt)
        if nxt and period:
            while nxt < today:
                nxt = add_period(nxt, period)
        out.append(Subscription(
            key=f"manual:{m.get('name', '?')}", name=m.get("name", "?"), status=MANUAL,
            amount=m.get("amount"), currency=m.get("currency"), period=period,
            period_source="your config", next_date=nxt, cancel_url=m.get("cancel_url"),
        ))
    return out


def find(subs: list[Subscription], query: str) -> list[Subscription]:
    q = query.lower()
    return [s for s in subs if q in s.name.lower() or q in s.key.lower()] or [
        s for s in subs if re.sub(r"\W", "", q) in re.sub(r"\W", "", s.name.lower())
    ]
