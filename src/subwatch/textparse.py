"""Pull the useful bits out of a receipt's text: amounts, currencies, dates and billing periods.

Handles English, Danish and Dutch wording, and both 1,234.56 and 1.234,56 number styles.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser

# ---------------------------------------------------------------- HTML → text


class _TextExtractor(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}
    SKIP = {"script", "style", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
        elif tag == "td":
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _TextExtractor()
    try:
        p.feed(html)
        p.close()
    except Exception:  # malformed HTML: keep whatever was read
        pass
    text = "".join(p.parts)
    text = re.sub(r"[ \t\r\f\v​‌­]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


# ---------------------------------------------------------------- amounts

# Longest tokens first so "US$" wins over "$" and "kr." over "kr".
_CURRENCY_TOKENS: list[tuple[str, str]] = [
    ("US$", "USD"), ("CA$", "CAD"), ("AU$", "AUD"), ("A$", "AUD"), ("C$", "CAD"),
    ("USD", "USD"), ("EUR", "EUR"), ("GBP", "GBP"), ("DKK", "DKK"), ("SEK", "SEK"),
    ("NOK", "NOK"), ("CHF", "CHF"), ("CAD", "CAD"), ("AUD", "AUD"), ("PLN", "PLN"),
    ("kroner", "KR"), ("euro", "EUR"), ("kr.", "KR"), ("kr", "KR"), ("$", "USD"), ("€", "EUR"), ("£", "GBP"),
]
_CUR_RE = "|".join(re.escape(t) for t, _ in _CURRENCY_TOKENS)
_CUR_MAP = {t.lower(): c for t, c in _CURRENCY_TOKENS}

# 1,234.56 | 1.234,56 | 1 234,56 (non-breaking space) | 12,99 | 12.99 | 12
_NUM = r"\d{1,3}(?:[.,  ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
_AMOUNT_RE = re.compile(
    rf"(?<![\w.,])(?P<cur1>{_CUR_RE})\s?(?P<num1>{_NUM})(?![\d])"
    rf"|(?<![\w.,])(?P<num2>{_NUM})\s?(?P<cur2>{_CUR_RE})(?![A-Za-zÆØÅæøå])",
    re.IGNORECASE,
)

_TOTAL_RE = re.compile(
    r"(?<!sub)(?<!sub-)(?<!sub )\b("
    r"grand total|total amount|total|amount charged|amount paid|amount due|you paid|charged|"
    r"i alt|at betale|beløb|betalt|totalbeløb|"
    r"totaal|bedrag|betaald|te betalen"
    r")\b",
    re.IGNORECASE,
)


def _to_number(raw: str) -> float | None:
    s = raw.replace(" ", "").replace(" ", "")
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        thou = "." if dec == "," else ","
        s = s.replace(thou, "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        head, _, tail = s.rpartition(sep)
        if len(tail) == 3:  # 1.234 / 1,234 / 1.234.567 → all thousands separators
            s = s.replace(sep, "")
        else:  # 12,99 / 1.234.56 → last one is the decimal point
            s = head.replace(sep, "") + "." + tail
    try:
        return float(s)
    except ValueError:
        return None


@dataclass
class Money:
    amount: float
    currency: str  # ISO code; "KR" means "some krone" until resolved
    pos: int


def find_amounts(text: str) -> list[Money]:
    out = []
    for m in _AMOUNT_RE.finditer(text):
        cur = m.group("cur1") or m.group("cur2")
        num = m.group("num1") or m.group("num2")
        value = _to_number(num)
        if value is None or value > 100_000:
            continue
        out.append(Money(value, _CUR_MAP[cur.lower()], m.start()))
    return out


def pick_amount(subject: str, body: str, kr_currency: str = "DKK") -> Money | None:
    """The charged amount: the figure after the last 'Total'-like word, else the first figure."""
    body_amounts = find_amounts(body)
    best: Money | None = None
    for kw in _TOTAL_RE.finditer(body):
        after = [a for a in body_amounts if kw.end() <= a.pos <= kw.end() + 80]
        if after:
            best = after[0]
    if best is None:
        subj = find_amounts(subject)
        best = subj[0] if subj else (body_amounts[0] if body_amounts else None)
    if best and best.currency == "KR":
        best = Money(best.amount, kr_currency, best.pos)
    return best


# ---------------------------------------------------------------- dates

_MONTHS = {
    # English
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
    "sept": 9, "oct": 10, "nov": 11, "dec": 12,
    # Danish
    "januar": 1, "februar": 2, "marts": 3, "maj": 5, "juni": 6, "juli": 7, "oktober": 10,
    "okt": 10,
    # Dutch
    "januari": 1, "februari": 2, "maart": 3, "mei": 5, "augustus": 8, "mrt": 3,
}
_MON = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE_RES = [
    # January 14, 2027 / Jan. 14 2027
    (re.compile(rf"\b(?P<mon>{_MON})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y>\d{{4}})\b", re.I), "mdy_name"),
    # 14 January 2027 / 14. januar 2027 / 14 jan, 2027
    (re.compile(rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\.?\s+(?P<mon>{_MON})\.?,?\s+(?P<y>\d{{4}})\b", re.I), "dmy_name"),
    # 2027-01-14
    (re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})\b"), "iso"),
    # 14.01.2027 (always day first)
    (re.compile(r"\b(?P<a>\d{1,2})\.(?P<b>\d{1,2})\.(?P<y>\d{4})\b"), "dot"),
    # 01/14/2027 or 14/01/2027 or 14-01-2027
    (re.compile(r"\b(?P<a>\d{1,2})[/-](?P<b>\d{1,2})[/-](?P<y>\d{4})\b"), "slash"),
]


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str, us_order: bool = False) -> list[tuple[int, date]]:
    """All dates in the text with their positions. `us_order` decides 01/02/2027."""
    found: dict[int, date] = {}
    for rx, kind in _DATE_RES:
        for m in rx.finditer(text):
            if any(abs(m.start() - p) < 3 for p in found):
                continue
            y = int(m.group("y"))
            if kind in ("mdy_name", "dmy_name"):
                dt = _mk(y, _MONTHS[m.group("mon").lower()], int(m.group("d")))
            elif kind == "iso":
                dt = _mk(y, int(m.group("m")), int(m.group("d")))
            elif kind == "dot":
                dt = _mk(y, int(m.group("b")), int(m.group("a")))
            else:
                a, b = int(m.group("a")), int(m.group("b"))
                if a > 12:
                    dt = _mk(y, b, a)
                elif b > 12:
                    dt = _mk(y, a, b)
                else:
                    dt = _mk(y, a, b) if us_order else _mk(y, b, a)
            if dt:
                found[m.start()] = dt
    return sorted(found.items())


_RENEW_RE = re.compile(
    r"renew(?:s|al|ed)?|auto-renew|next (?:billing|payment|charge|invoice|bill)|billing date|"
    r"will be (?:charged|billed)|charged on|billed on|"
    r"fornye[st]|fornyelse|næste (?:betaling|opkrævning|træk|faktura)|trækkes|"
    r"verleng(?:d|t|ing)|volgende (?:betaling|afschrijving|factuur)|wordt (?:afgeschreven|verlengd)",
    re.I,
)
_TRIAL_RE = re.compile(r"trial|prøveperiode|proefperiode|gratis periode", re.I)
_TRIAL_END_RE = re.compile(
    r"(?:trial|prøveperiode|proefperiode)[^.\n]{0,60}?(?:end|expire|udløb|slut|afloop|eindigt|loopt af)"
    r"|(?:end|expire)s?[^.\n]{0,30}?trial",
    re.I,
)


def _date_after(text: str, start: int, dates: list[tuple[int, date]], window: int = 140) -> date | None:
    for pos, dt in dates:
        if start <= pos <= start + window:
            return dt
    return None


def find_renewal_date(text: str, sent: date, us_order: bool = False) -> date | None:
    """The first date after a 'renews on' / 'next payment' phrase that lies after the email date."""
    dates = find_dates(text, us_order)
    candidates = []
    for m in _RENEW_RE.finditer(text):
        dt = _date_after(text, m.start(), dates)
        if dt and sent < dt <= date(sent.year + 2, 12, 31):
            candidates.append(dt)
    return min(candidates) if candidates else None


def find_trial_end(subject: str, text: str, sent: date, us_order: bool = False) -> date | None:
    if not (_TRIAL_RE.search(subject) or _TRIAL_RE.search(text)):
        return None
    dates = find_dates(text, us_order)
    for m in _TRIAL_END_RE.finditer(text):
        dt = _date_after(text, m.start(), dates, window=160)
        if dt and sent <= dt <= date(sent.year + 1, 12, 31):
            return dt
    return None


# ---------------------------------------------------------------- billing period

PERIOD_DAYS = {"weekly": 7, "monthly": 30, "quarterly": 91, "semiannual": 182, "annual": 365}

_PERIOD_WORDS = {
    "annual": r"annual(?:ly)?|yearly|per year|a year|/\s?(?:year|yr)\b|12 months|"
              r"årlig[t]?|pr\.? år|om året|per år|jaarlijks|per jaar|/\s?jaar",
    "monthly": r"monthly|per month|a month|/\s?(?:month|mo)\b|månedlig[t]?|pr\.? (?:md|måned)|"
               r"om måneden|maandelijks|per maand|/\s?maand",
    "quarterly": r"quarterly|every 3 months|kvartal(?:svis)?|per kvartal|per kwartaal|driemaandelijks",
    "weekly": r"weekly|per week|ugentlig|wekelijks",
}
_PERIOD_RES = {k: re.compile(rf"(?:{v})", re.I) for k, v in _PERIOD_WORDS.items()}


def period_hint(subject: str, text: str) -> str | None:
    """Billing period stated in the email, if one clearly dominates. Subject counts triple."""
    scores = {}
    for period, rx in _PERIOD_RES.items():
        s = 3 * len(rx.findall(subject)) + len(rx.findall(text[:4000]))
        if s:
            scores[period] = s
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None
    return ranked[0][0]


SUBSCRIPTION_WORDS = re.compile(
    r"subscription|renew|membership|your plan|premium|pro plan|"
    r"abonnement|fornyelse|medlemskab|lidmaatschap|verlenging",
    re.I,
)
