"""Where the results go: the terminal, a calendar file, Apple Reminders, JSON/CSV."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import subprocess
from collections import defaultdict
from datetime import date, datetime, timezone

from .detect import (
    ACTIVE, DUE, MANUAL, MISSED, PERIOD_LABEL, POSSIBLE, TRIAL, Subscription,
)

# ---------------------------------------------------------------- terminal


def money(amount: float | None, currency: str | None) -> str:
    if amount is None:
        return "?"
    return f"{amount:,.2f} {currency or ''}".strip()


def _days(d: date, today: date) -> str:
    n = (d - today).days
    if n == 0:
        return "today"
    if n == 1:
        return "tomorrow"
    if n < 0:
        return f"{-n} d ago"
    return f"in {n} d"


def _table(rows: list[list[str]], right: set[int] = frozenset()) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = []
    for r in rows:
        cells = [c.rjust(w) if i in right else c.ljust(w) for i, (c, w) in enumerate(zip(r, widths))]
        lines.append("  " + "  ".join(cells).rstrip())
    return "\n".join(lines)


def report(subs: list[Subscription], today: date, show_keys: bool = False) -> str:
    out = []
    upcoming = [s for s in subs if s.status in (ACTIVE, DUE, TRIAL, MANUAL) and s.next_date]
    if upcoming:
        out.append("Coming up")
        rows = []
        for s in upcoming:
            what = "trial ends" if s.status == TRIAL else ("due now" if s.status == DUE else "")
            row = [
                s.next_date.isoformat(), _days(s.next_date, today), s.name,
                money(s.amount, s.currency) if s.status != TRIAL else "",
                f"every {PERIOD_LABEL[s.period]}" if s.period else "",
                what or (f"({s.period_source})" if s.period_source else ""),
            ]
            if show_keys:
                row.append(s.key)
            rows.append(row)
        out.append(_table(rows, right={3}))

    missed = [s for s in subs if s.status == MISSED]
    if missed:
        out.append("\nProbably cancelled (the expected charge never showed up)")
        out.append(_table([
            [s.name, money(s.amount, s.currency), f"last charged {s.last_charge}",
             f"expected around {s.next_date}"] + ([s.key] if show_keys else [])
            for s in missed
        ]))

    possible = [s for s in subs if s.status == POSSIBLE]
    if possible:
        out.append("\nMaybe subscriptions (one receipt, no sign of how often)")
        out.append(_table([
            [s.name, money(s.amount, s.currency), f"charged {s.last_charge or '?'}"]
            + ([s.key] if show_keys else [])
            for s in possible
        ]))

    totals: dict[str, float] = defaultdict(float)
    for s in subs:
        if s.status in (ACTIVE, DUE, MANUAL) and s.monthly_cost and s.currency:
            totals[s.currency] += s.monthly_cost
    if totals:
        parts = " + ".join(f"{v:,.2f} {c}" for c, v in sorted(totals.items(), key=lambda kv: -kv[1]))
        out.append(f"\nPer month, yearly plans spread out: {parts}")
    if not out:
        out.append("No subscriptions found.")
    return "\n".join(out)


def explain(s: Subscription) -> str:
    lines = [f"{s.name}  [{s.key}]", f"  status: {s.status}"]
    if s.period:
        lines.append(f"  billed every {PERIOD_LABEL[s.period]} (from {s.period_source})")
    if s.next_date:
        lines.append(f"  next: {s.next_date}")
    if s.cancel_url:
        lines.append(f"  cancel at: {s.cancel_url}")
    lines.append("  emails:")
    for r in s.receipts:
        bits = [r.sent.isoformat(), money(r.amount, r.currency) if r.amount else "-"]
        if r.notice:
            bits.append("(notice)")
        if r.renewal_date:
            bits.append(f"renews {r.renewal_date}")
        if r.trial_end:
            bits.append(f"trial ends {r.trial_end}")
        lines.append(f"    {'  '.join(bits)}  \"{r.subject[:70]}\"  <{r.sender_addr}>")
    return "\n".join(lines)


# ---------------------------------------------------------------- calendar (.ics)

_RRULE = {
    "weekly": "FREQ=WEEKLY", "monthly": "FREQ=MONTHLY", "quarterly": "FREQ=MONTHLY;INTERVAL=3",
    "semiannual": "FREQ=MONTHLY;INTERVAL=6", "annual": "FREQ=YEARLY",
}


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def _uid(s: Subscription) -> str:
    return hashlib.sha1(s.key.encode()).hexdigest()[:16] + "@subwatch"


def _alarm_trigger(days_before: int) -> str:
    # All-day events start at midnight; fire at 09:00 on the day `days_before` days earlier.
    if days_before <= 0:
        return "PT9H"
    return f"-P{days_before - 1}DT15H"


def to_ics(subs: list[Subscription], remind_days_before: list[int]) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//unfenced//subwatch//EN",
        "CALSCALE:GREGORIAN", "X-WR-CALNAME:Subscriptions",
    ]
    for s in subs:
        if s.status not in (ACTIVE, DUE, TRIAL, MANUAL) or not s.next_date:
            continue
        if s.status == TRIAL:
            title = f"Trial ends: {s.name}"
        else:
            title = f"{s.name} renews ({money(s.amount, s.currency)})"
        desc = [f"Billed every {PERIOD_LABEL[s.period]}." if s.period else "Billing period unknown."]
        if s.cancel_url:
            desc.append(f"Cancel: {s.cancel_url}")
        desc.append("From subwatch; re-run a scan to refresh.")
        start = s.next_date
        lines += [
            "BEGIN:VEVENT",
            f"UID:{_uid(s)}",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
            f"DTEND;VALUE=DATE:{date.fromordinal(start.toordinal() + 1):%Y%m%d}",
            f"SUMMARY:{_esc(title)}",
            f"DESCRIPTION:{_esc(chr(10).join(desc))}",
            "TRANSP:TRANSPARENT",
        ]
        if s.cancel_url:
            lines.append(f"URL:{s.cancel_url}")
        if s.period and s.status != TRIAL:
            lines.append(f"RRULE:{_RRULE[s.period]}")
        for d in remind_days_before:
            lines += [
                "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(title)}",
                f"TRIGGER:{_alarm_trigger(d)}", "END:VALARM",
            ]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


# ---------------------------------------------------------------- Apple Reminders

REMINDERS_LIST = "Subscriptions"
_TAG = "[subwatch]"


def _as(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def reminders_script(subs: list[Subscription], days_before: int, today: date) -> str:
    """AppleScript that replaces subwatch's open reminders in the "Subscriptions" list.

    Reminders you completed or wrote yourself are left alone."""
    out = [
        'tell application "Reminders"',
        f"  if not (exists list {_as(REMINDERS_LIST)}) then make new list with properties {{name:{_as(REMINDERS_LIST)}}}",
        f"  set L to list {_as(REMINDERS_LIST)}",
        f"  delete (every reminder of L whose completed is false and body contains {_as(_TAG)})",
    ]
    for s in subs:
        if s.status not in (ACTIVE, DUE, TRIAL, MANUAL) or not s.next_date:
            continue
        remind = date.fromordinal(max(today.toordinal(), s.next_date.toordinal() - days_before))
        if s.status == TRIAL:
            title = f"Trial ends: {s.name} ({s.next_date:%d %b})"
        else:
            title = f"{s.name} renews {s.next_date:%d %b}: {money(s.amount, s.currency)}"
        body = (f"Cancel: {s.cancel_url}\n" if s.cancel_url else "") + _TAG
        out += [
            "  set d to current date",
            "  set day of d to 1",
            f"  set year of d to {remind.year}",
            f"  set month of d to {remind.month}",
            f"  set day of d to {remind.day}",
            "  set time of d to 9 * hours",
            f"  make new reminder at end of L with properties {{name:{_as(title)}, body:{_as(body)}, remind me date:d}}",
        ]
    out.append("end tell")
    return "\n".join(out)


def sync_reminders(script: str) -> tuple[bool, str]:
    r = subprocess.run(["osascript", "-"], input=script, capture_output=True, text=True)
    return r.returncode == 0, (r.stderr or r.stdout).strip()


# ---------------------------------------------------------------- JSON / CSV

COLUMNS = ["name", "status", "amount", "currency", "period", "next_date", "last_charge", "cancel_url", "key"]


def _row(s: Subscription) -> dict:
    return {
        "name": s.name, "status": s.status, "amount": s.amount, "currency": s.currency,
        "period": s.period, "next_date": s.next_date.isoformat() if s.next_date else None,
        "last_charge": s.last_charge.isoformat() if s.last_charge else None,
        "cancel_url": s.cancel_url, "key": s.key,
    }


def to_json(subs: list[Subscription]) -> str:
    return json.dumps([_row(s) for s in subs], indent=2, ensure_ascii=False)


def to_csv(subs: list[Subscription]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS)
    w.writeheader()
    for s in subs:
        w.writerow(_row(s))
    return buf.getvalue()
