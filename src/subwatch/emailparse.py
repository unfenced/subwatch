"""Turn one raw email into a Receipt: who charged what, when, and what it says about the next charge.

Only these extracted fields are kept; the email body itself is never stored.
"""
from __future__ import annotations

import email
import hashlib
import re
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime
from email import policy
from email.utils import parseaddr, parsedate_to_datetime

from .services import (
    PLATFORM_BRANDS,
    PROCESSOR_BRANDS,
    clean_display_name,
    registrable_domain,
    strip_company_suffix,
)
from .textparse import (
    SUBSCRIPTION_WORDS,
    find_renewal_date,
    find_trial_end,
    html_to_text,
    period_hint,
    pick_amount,
)


@dataclass
class Receipt:
    msg_id: str
    account: str
    sent: date
    sender_name: str
    sender_addr: str
    domain: str
    subject: str
    merchant: str
    amount: float | None = None
    currency: str | None = None
    renewal_date: date | None = None
    trial_end: date | None = None
    period: str | None = None
    subscriptionish: bool = False
    notice: bool = False  # a reminder/failed payment, not a completed charge

    @property
    def is_charge(self) -> bool:
        return bool(self.amount) and not self.notice

    @property
    def key(self) -> str:
        """Which subscription this receipt belongs to."""
        brand = self.domain.split(".")[0]
        if brand in PLATFORM_BRANDS and self.amount:
            # Apple, Google, Amazon… bill many things from one address: split by price.
            return f"{self.domain}:{self.currency}{self.amount:.2f}"
        if brand in PROCESSOR_BRANDS:
            return f"{self.domain}:{self.merchant.lower()}"
        return self.domain

    def to_json(self) -> dict:
        d = asdict(self)
        for k in ("sent", "renewal_date", "trial_end"):
            d[k] = d[k].isoformat() if d[k] else None
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Receipt":
        names = {f.name for f in fields(cls)}
        d = {k: v for k, v in d.items() if k in names}
        for k in ("sent", "renewal_date", "trial_end"):
            d[k] = date.fromisoformat(d[k]) if d.get(k) else None
        return cls(**d)


_NOTICE_RE = re.compile(
    r"will renew|renews soon|upcoming|reminder|about to (?:renew|expire)|is expiring|"
    r"payment (?:failed|declined|problem)|update your payment|card (?:declined|expired)|"
    r"trial (?:has )?start|welcome to your (?:free )?trial|"
    r"påmindelse|fornyes snart|bliver fornyet|betaling(?:en)? mislykkedes|afvist|"
    r"herinnering|wordt binnenkort|betaling mislukt|afgewezen",
    re.I,
)

_MERCHANT_RES = [
    # PayPal: "Receipt for your payment to Acme Ltd" / "Kvittering for din betaling til …" / "… aan …"
    re.compile(r"(?:payment|betaling) (?:to|til|aan) (?P<m>.+?)(?:\s*[.(\[]|$)", re.I),
    # Stripe, Paddle…: "Your receipt from Notion Labs, Inc. #1234-5678"
    re.compile(
        r"(?:receipt|invoice|kvittering|faktura|factuur|ontvangstbewijs) (?:from|fra|van) "
        r"(?P<m>.+?)(?:\s+#[\w-]+|\s*[(\[]|\.?$)",
        re.I,
    ),
]


def _merchant(subject: str, display_name: str, domain: str) -> str:
    brand = domain.split(".")[0]
    if brand in PROCESSOR_BRANDS:
        for rx in _MERCHANT_RES:
            m = rx.search(subject)
            if m:
                name = strip_company_suffix(m.group("m").strip(" .,:-"))
                if name and name.lower() not in PROCESSOR_BRANDS:
                    return name
    return clean_display_name(display_name, domain)


def _part_text(part) -> str:
    try:
        return part.get_content()
    except Exception:
        payload = part.get_payload(decode=True) or b""
        return payload.decode("utf-8", "replace")


def body_text(msg) -> str:
    plain = msg.get_body(preferencelist=("plain",))
    html = msg.get_body(preferencelist=("html",))
    text = _part_text(plain) if plain is not None else ""
    if html is not None and len(text.strip()) < 200:
        text = html_to_text(_part_text(html))
    return text


def _sent_date(msg) -> date | None:
    raw = msg.get("Date")
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(str(raw))
        return dt.date() if isinstance(dt, datetime) else None
    except (TypeError, ValueError, IndexError):
        return None


def parse_message(raw: bytes, account: str, kr_currency: str = "DKK", fallback_date: date | None = None) -> Receipt | None:
    """A Receipt if the email mentions an amount, a renewal date or a trial end; otherwise None."""
    msg = email.message_from_bytes(raw, policy=policy.default)
    try:
        subject = re.sub(r"\s+", " ", str(msg.get("Subject", "") or "")).strip()
        name, addr = parseaddr(str(msg.get("From", "") or ""))
    except Exception:
        return None
    sent = _sent_date(msg) or fallback_date
    if sent is None:
        return None
    try:
        text = body_text(msg)
    except Exception:
        text = ""

    money = pick_amount(subject, text, kr_currency)
    us = bool(money and money.currency == "USD")
    renewal = find_renewal_date(subject + "\n" + text, sent, us_order=us)
    trial = find_trial_end(subject, text, sent, us_order=us)
    if money is None and renewal is None and trial is None:
        return None

    domain = registrable_domain(addr.split("@")[-1].lower()) if "@" in addr else ""
    msg_id = str(msg.get("Message-ID", "") or "").strip() or hashlib.sha1(raw[:4096]).hexdigest()
    return Receipt(
        msg_id=msg_id,
        account=account,
        sent=sent,
        sender_name=name,
        sender_addr=addr.lower(),
        domain=domain,
        subject=subject,
        merchant=_merchant(subject, name, domain),
        amount=money.amount if money else None,
        currency=money.currency if money else None,
        renewal_date=renewal,
        trial_end=trial,
        period=period_hint(subject, text),
        subscriptionish=bool(SUBSCRIPTION_WORDS.search(subject) or SUBSCRIPTION_WORDS.search(text[:3000])),
        notice=bool(_NOTICE_RE.search(subject)),
    )
