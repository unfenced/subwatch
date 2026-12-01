"""Settings from ~/.subwatch/config.toml, merged over sensible defaults."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .services import IMAP_SERVERS


def home() -> Path:
    return Path(os.environ.get("SUBWATCH_HOME", Path.home() / ".subwatch")).expanduser()


# Words searched for in subject lines on the mail server. Plain ASCII on purpose: some servers
# don't support searching for non-ASCII text ("veperiode" matches "prøveperiode").
DEFAULT_SUBJECT_KEYWORDS = [
    # English
    "receipt", "invoice", "billing", "subscription", "renew", "payment", "charged",
    "trial", "membership", "your plan",
    # Danish
    "kvittering", "faktura", "abonnement", "fornyelse", "fornyes", "betaling", "veperiode",
    "medlemskab",
    # Dutch
    "factuur", "verlenging", "verlengd", "ontvangstbewijs", "proefperiode", "lidmaatschap",
]

DEFAULT_EXCLUDE_SENDERS = [
    "uber.com", "lyft.com", "bolt.eu", "doordash.com", "deliveroo", "wolt.com", "just-eat",
    "thuisbezorgd.nl", "booking.com", "airbnb.com", "ryanair.com", "easyjet.com",
]

DEFAULT_EXCLUDE_SUBJECT_WORDS = [
    "refund", "shipped", "shipping", "delivered", "out for delivery", "return",
    "password", "verify", "verification", "sign-in", "security alert",
    "tilbagebetaling", "refusion", "afsendt", "leveret",
    "terugbetaling", "verzonden", "bezorgd",
]


@dataclass
class Account:
    email: str
    imap_host: str
    imap_port: int = 993
    username: str | None = None
    folders: list[str] = field(default_factory=lambda: ["INBOX"])

    @property
    def login(self) -> str:
        return self.username or self.email


@dataclass
class Config:
    accounts: list[Account] = field(default_factory=list)
    lookback_months: int = 15
    remind_days_before: list[int] = field(default_factory=lambda: [7, 1])
    kr_currency: str = "DKK"
    subject_keywords: list[str] = field(default_factory=lambda: list(DEFAULT_SUBJECT_KEYWORDS))
    include_senders: list[str] = field(default_factory=list)
    exclude_senders: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE_SENDERS))
    exclude_subject_words: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE_SUBJECT_WORDS))
    overrides: dict[str, dict] = field(default_factory=dict)
    manual: list[dict] = field(default_factory=list)

    def override_for(self, key: str, name: str) -> dict:
        ov = {k.lower(): v for k, v in self.overrides.items()}
        return ov.get(key.lower()) or ov.get(name.lower()) or {}


class ConfigError(Exception):
    pass


def _account(d: dict) -> Account:
    addr = d.get("email")
    if not addr or "@" not in addr:
        raise ConfigError("Every [[accounts]] entry needs an email = \"…\"")
    host, port = d.get("imap_host"), d.get("imap_port")
    if not host:
        domain = addr.split("@")[-1].lower()
        if domain not in IMAP_SERVERS:
            raise ConfigError(f"Don't know the mail server for {domain}; add imap_host = \"…\" to that account.")
        host, default_port = IMAP_SERVERS[domain]
        port = port or default_port
    folders = d.get("folders") or ["INBOX"]
    return Account(addr, host, int(port or 993), d.get("username"), list(folders))


def load(path: Path | None = None) -> Config:
    path = path or home() / "config.toml"
    if not path.exists():
        return Config()
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e

    crit = data.get("criteria", {})
    cfg = Config(
        accounts=[_account(a) for a in data.get("accounts", [])],
        lookback_months=int(data.get("lookback_months", 15)),
        remind_days_before=[int(x) for x in data.get("remind_days_before", [7, 1])],
        kr_currency=str(data.get("kr_currency", "DKK")).upper(),
        overrides=data.get("overrides", {}),
        manual=data.get("manual", []),
    )
    # Lists in [criteria] add to the defaults; replace_defaults = true starts from empty.
    replace = crit.get("replace_defaults", False)
    for attr in ("subject_keywords", "include_senders", "exclude_senders", "exclude_subject_words"):
        extra = [str(x) for x in crit.get(attr, [])]
        base = [] if replace else getattr(cfg, attr)
        merged = base + [x for x in extra if x not in base]
        setattr(cfg, attr, [x.lower() if attr != "subject_keywords" else x for x in merged])
    for p in [o.get("period") for o in cfg.overrides.values()] + [m.get("period") for m in cfg.manual]:
        if p and p not in ("weekly", "monthly", "quarterly", "semiannual", "annual"):
            raise ConfigError(f"period = \"{p}\" should be weekly, monthly, quarterly, semiannual or annual")
    return cfg


TEMPLATE = '''\
# subwatch settings. Lists under [criteria] are added to the built-in defaults.

lookback_months = 15          # how far back to read; over 12 so yearly plans are found
remind_days_before = [7, 1]   # calendar/Reminders alerts this many days before each charge
kr_currency = "DKK"           # what "kr" means in receipts (DKK, SEK or NOK)

[[accounts]]
email = "you@icloud.com"
folders = ["INBOX"]           # or ["*"] for every folder except Trash, Junk, Sent and Drafts
# imap_host = "imap.example.com"   # only needed if your provider isn't recognised

# [[accounts]]
# email = "you@gmail.com"

[criteria]
# Extra words to look for in subject lines (English, Danish and Dutch are built in).
subject_keywords = []
# Always read mail from these senders, whatever the subject says.
include_senders = []          # e.g. ["netflix.com", "patreon.com"]
# Never count mail from these senders or with these words in the subject.
exclude_senders = []          # e.g. ["bol.com"]
exclude_subject_words = []
# replace_defaults = true     # start from empty lists instead of the defaults

# Fix how something is recognised. The key is the name or key shown by `subwatch list --keys`.
# [overrides."netflix.com"]
# name = "Netflix (family)"
# period = "monthly"          # weekly, monthly, quarterly, semiannual or annual
# ignore = true               # leave it out of everything

# Subscriptions that never email a receipt.
# [[manual]]
# name = "Domain name"
# amount = 15.00
# currency = "EUR"
# period = "annual"
# next = "2027-03-01"
'''
