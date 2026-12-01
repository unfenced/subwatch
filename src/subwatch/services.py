"""Known services, payment processors and mail servers.

The service list and cancellation links started from inboxscan (MIT, see LICENSE-inboxscan).
"""
from __future__ import annotations

import re

# Payment processors send receipts on behalf of the real service; the merchant is in the
# subject line or the sender's display name.
PROCESSOR_BRANDS = {
    "stripe", "paypal", "paddle", "fastspring", "lemonsqueezy", "chargebee", "recurly",
    "gumroad", "braintreegateway", "mollie", "2checkout", "zuora", "chargify",
}
# Platforms that bill many different things from one address; their receipts are told apart
# by price.
PLATFORM_BRANDS = {"apple", "itunes", "google", "amazon", "microsoft"}

# Registrable domain → (display name, where to cancel)
KNOWN_SERVICES: dict[str, tuple[str, str | None]] = {
    "netflix.com": ("Netflix", "https://www.netflix.com/cancelplan"),
    "spotify.com": ("Spotify", "https://www.spotify.com/account/subscription/"),
    "notion.so": ("Notion", "https://www.notion.so/profile/billing"),
    "adobe.com": ("Adobe", "https://account.adobe.com/plans"),
    "github.com": ("GitHub", "https://github.com/settings/billing"),
    "figma.com": ("Figma", "https://www.figma.com/settings"),
    "linear.app": ("Linear", "https://linear.app/settings/billing"),
    "slack.com": ("Slack", None),
    "zoom.us": ("Zoom", "https://zoom.us/billing"),
    "dropbox.com": ("Dropbox", "https://www.dropbox.com/account/plan"),
    "atlassian.com": ("Atlassian", "https://admin.atlassian.com/"),
    "anthropic.com": ("Claude", "https://claude.ai/settings/billing"),
    "openai.com": ("ChatGPT", "https://chatgpt.com/#settings/Subscription"),
    "canva.com": ("Canva", "https://www.canva.com/settings/billing-and-teams"),
    "audible.com": ("Audible", "https://www.audible.com/account/optout"),
    "skillshare.com": ("Skillshare", "https://www.skillshare.com/settings/membership"),
    "duolingo.com": ("Duolingo", None),
    "grammarly.com": ("Grammarly", "https://account.grammarly.com/subscription"),
    "1password.com": ("1Password", "https://my.1password.com/"),
    "dashlane.com": ("Dashlane", None),
    "bitwarden.com": ("Bitwarden", "https://vault.bitwarden.com/#/settings/subscription"),
    "nordvpn.com": ("NordVPN", "https://my.nordaccount.com/"),
    "expressvpn.com": ("ExpressVPN", "https://www.expressvpn.com/subscriptions"),
    "protonmail.com": ("Proton", "https://account.proton.me/dashboard"),
    "proton.me": ("Proton", "https://account.proton.me/dashboard"),
    "disneyplus.com": ("Disney+", "https://www.disneyplus.com/account/subscription"),
    "hbomax.com": ("Max", None),
    "max.com": ("Max", None),
    "viaplay.com": ("Viaplay", None),
    "viaplay.dk": ("Viaplay", None),
    "tv2.dk": ("TV 2 Play", None),
    "videoland.com": ("Videoland", None),
    "youtube.com": ("YouTube Premium", "https://www.youtube.com/paid_memberships"),
    "tidal.com": ("TIDAL", None),
    "deezer.com": ("Deezer", None),
    "qobuz.com": ("Qobuz", None),
    "storytel.com": ("Storytel", None),
    "mofibo.com": ("Mofibo", None),
    "nytimes.com": ("New York Times", None),
    "economist.com": ("The Economist", None),
    "medium.com": ("Medium", None),
    "substack.com": ("Substack", None),
    "patreon.com": ("Patreon", "https://www.patreon.com/settings/memberships"),
    "cursor.com": ("Cursor", "https://cursor.com/settings"),
    "cursor.sh": ("Cursor", "https://cursor.com/settings"),
    "vercel.com": ("Vercel", "https://vercel.com/account/billing"),
    "render.com": ("Render", None),
    "railway.app": ("Railway", None),
    "supabase.com": ("Supabase", None),
    "cloudflare.com": ("Cloudflare", "https://dash.cloudflare.com/?to=/:account/billing"),
    "digitalocean.com": ("DigitalOcean", None),
    "hetzner.com": ("Hetzner", None),
    "namecheap.com": ("Namecheap", None),
    "godaddy.com": ("GoDaddy", None),
    "mailchimp.com": ("Mailchimp", None),
    "replicate.com": ("Replicate", None),
    "x.ai": ("Grok", None),
    "soundcloud.com": ("SoundCloud", None),
    "suno.com": ("Suno", None),
    "midjourney.com": ("Midjourney", "https://www.midjourney.com/account"),
    "perplexity.ai": ("Perplexity", None),
    "jetbrains.com": ("JetBrains", "https://account.jetbrains.com/licenses"),
    "setapp.com": ("Setapp", None),
    "backblaze.com": ("Backblaze", None),
    "strava.com": ("Strava", None),
    "headspace.com": ("Headspace", None),
    "linkedin.com": ("LinkedIn Premium", None),
    "apple.com": ("Apple", "https://apps.apple.com/account/subscriptions"),
    "itunes.com": ("Apple", "https://apps.apple.com/account/subscriptions"),
    "google.com": ("Google", "https://play.google.com/store/account/subscriptions"),
    "amazon.com": ("Amazon", None),
    "microsoft.com": ("Microsoft", "https://account.microsoft.com/services"),
}

_TWO_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}


def registrable_domain(host: str) -> str:
    """email.netflix.com → netflix.com, mail.example.co.uk → example.co.uk."""
    parts = [p for p in host.strip(".").split(".") if p]
    if len(parts) >= 3 and parts[-2] in _TWO_LEVEL and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def known(domain: str) -> tuple[str, str | None] | None:
    if domain in KNOWN_SERVICES:
        return KNOWN_SERVICES[domain]
    brand = domain.split(".")[0]
    for d, info in KNOWN_SERVICES.items():
        if d.split(".")[0] == brand:  # amazon.de, apple.dk, paypal.nl…
            return info
    return None


_GENERIC = re.compile(
    r"\b(no-?reply|do-?not-?reply|billing|receipts?|invoices?|payments?|accounts?|support|team|"
    r"notifications?|info|service|customer|care|hello|the|kundeservice|klantenservice)\b",
    re.I,
)


_COMPANY_SUFFIX = re.compile(
    r"(?:,?\s+(?:inc|llc|ltd|limited|corp|co|gmbh|ag|ab|as|a/s|aps|bv|b\.v|nv|sa|sarl|srl|oy|plc|pty)\.?)+$",
    re.I,
)


def strip_company_suffix(name: str) -> str:
    """'Notion Labs, Inc.' → 'Notion Labs', 'Mullvad VPN AB' → 'Mullvad VPN'."""
    stripped = _COMPANY_SUFFIX.sub("", name).strip(" ,.")
    return stripped or name


def clean_display_name(display: str, domain: str) -> str:
    info = known(domain)
    if info and domain.split(".")[0] not in PROCESSOR_BRANDS:
        return info[0]
    name = re.sub(r"\s+via\s+.*$", "", display or "", flags=re.I)
    name = _GENERIC.sub(" ", strip_company_suffix(name))
    name = re.sub(r"[\s|,:\-–]+", " ", name).strip()
    if name and name.lower() not in PROCESSOR_BRANDS:
        return name
    brand = domain.split(".")[0] if domain else "unknown"
    return brand[:1].upper() + brand[1:]


IMAP_SERVERS: dict[str, tuple[str, int]] = {
    "gmail.com": ("imap.gmail.com", 993),
    "googlemail.com": ("imap.gmail.com", 993),
    "icloud.com": ("imap.mail.me.com", 993),
    "me.com": ("imap.mail.me.com", 993),
    "mac.com": ("imap.mail.me.com", 993),
    "outlook.com": ("outlook.office365.com", 993),
    "hotmail.com": ("outlook.office365.com", 993),
    "live.com": ("outlook.office365.com", 993),
    "live.nl": ("outlook.office365.com", 993),
    "live.dk": ("outlook.office365.com", 993),
    "msn.com": ("outlook.office365.com", 993),
    "yahoo.com": ("imap.mail.yahoo.com", 993),
    "fastmail.com": ("imap.fastmail.com", 993),
    "fastmail.fm": ("imap.fastmail.com", 993),
    "proton.me": ("127.0.0.1", 1143),  # needs Proton Mail Bridge running
    "protonmail.com": ("127.0.0.1", 1143),
    "zoho.com": ("imap.zoho.com", 993),
    "ziggo.nl": ("imap.ziggo.nl", 993),
    "kpnmail.nl": ("imap.kpnmail.nl", 993),
    "xs4all.nl": ("imap.xs4all.nl", 993),
    "gmx.com": ("imap.gmx.com", 993),
    "gmx.net": ("imap.gmx.net", 993),
}
