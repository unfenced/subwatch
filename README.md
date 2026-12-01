# subwatch

Finds your subscriptions in your own email and reminds you before they renew, including the
yearly ones and free trials that banking apps miss. Everything runs on your computer: it reads
your mailbox read-only, keeps only the few details it needs (who, how much, which date), and
sends nothing anywhere.

```
Coming up
  2026-12-05  in 4 d    Netflix      129.00 DKK  every month  (3 charges)
  2026-12-10  in 9 d    Apple         39.00 DKK  every month  (2 charges)
  2026-12-13  in 12 d   Linear        96.00 USD  every year   (email wording)
  2026-12-26  in 25 d   Readwise                 every month  trial ends
  2027-04-01  in 121 d  Notion Labs   96.00 USD  every year   (email wording)

Probably cancelled (the expected charge never showed up)
  Spotify  109.00 DKK  last charged 2026-08-01  expected around 2026-09-01

Maybe subscriptions (one receipt, no sign of how often)
  Mullvad VPN  5.00 EUR  charged 2026-11-01

Per month, yearly plans spread out: 168.00 DKK + 16.00 USD
```

## Setting it up

Needs [uv](https://docs.astral.sh/uv/). In this folder:

1. **Create the settings file** with your address:
   ```bash
   uv run subwatch init --email you@icloud.com
   ```
   It lands in `~/.subwatch/config.toml`. Open it to choose folders and search words (see
   below), or leave the defaults.

2. **Make an app-specific password** for your mail account. This is a separate password for
   one app, which you can revoke at any time without touching your real one.
   - iCloud: [account.apple.com](https://account.apple.com) → Sign-In and Security →
     App-Specific Passwords
   - Gmail: [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
     (needs 2-step verification on)
   - Outlook / Hotmail: Microsoft no longer lets apps sign in with passwords, so these don't
     work yet.

3. **Save it in the macOS Keychain** (you're asked for it; it never goes in a file):
   ```bash
   uv run subwatch auth add you@icloud.com
   ```

4. **Scan:**
   ```bash
   uv run subwatch scan
   ```
   The first scan reads 15 months of matching emails, which can take a few minutes. Later
   scans only read new ones. You can also **double-click `Subwatch.command`**.

## Getting reminders

Every scan writes **`~/.subwatch/subscriptions.ics`**, a calendar with one event per coming
charge or trial end. Each has alerts at 09:00 seven days and one day before (set
`remind_days_before`). Monthly and yearly ones repeat, so they keep reminding you even if
you don't scan again. Open the file to add it to Apple Calendar or another calendar app, ideally
into a calendar of its own (for example "Subscriptions") so you can replace it after a later
scan.

Or use **Apple Reminders**: `uv run subwatch scan --reminders` keeps a "Subscriptions" list up
to date, with each reminder due a week before the charge. It only replaces reminders it made
itself and leaves completed ones alone. macOS asks once whether subwatch may control Reminders.

## What it looks at: the criteria

On the mail server it searches subject lines for words like receipt, invoice, subscription,
renewal, payment and trial, plus their Danish (kvittering, faktura, abonnement, fornyelse,
prøveperiode…) and Dutch (factuur, verlenging, ontvangstbewijs, proefperiode…) equivalents,
going back `lookback_months` (15, so yearly plans show up). Only those emails are downloaded.
In `~/.subwatch/config.toml`:

```toml
[[accounts]]
email = "you@icloud.com"
folders = ["INBOX", "Archive"]   # or ["*"] for all folders except Trash, Junk, Sent, Drafts

[criteria]
subject_keywords = ["bon"]                    # extra words; the built-in ones stay
include_senders = ["patreon.com"]             # always read mail from these senders
exclude_senders = ["bol.com"]                 # never count these
exclude_subject_words = ["webinar"]
# replace_defaults = true                     # start from empty lists instead
```

From each email it takes the amount (EUR, DKK, USD, GBP and more, in 1.234,56 or 1,234.56
style), dates such as "renews on 14 January 2027", "fornyes 14. januar 2027" or "wordt verlengd
op 14 januari 2027", trial end dates, and words like "yearly" or "pr. måned". Receipts sent
through Stripe, PayPal and similar are put under the real merchant. Apple and Google receipts
are split by price, since many subscriptions come from the same address.

How often something bills comes from the gaps between charges when there are two or more,
otherwise from a renewal date in the email, otherwise from its wording. Shopping (the same shop
with very different amounts) is left out.

## When it gets something wrong

```bash
uv run subwatch list --keys          # each subscription's key
uv run subwatch explain netflix      # the emails behind it
```

Then fix it in the config:

```toml
[overrides."netflix.com"]            # the key, or the name shown
name = "Netflix (family)"
period = "annual"                    # weekly, monthly, quarterly, semiannual, annual
# ignore = true

[[manual]]                           # things that never email a receipt
name = "Domain name"
amount = 15.00
currency = "EUR"
period = "annual"
next = "2027-03-01"
```

`subwatch scan --rescan` reads everything again (useful after changing search words or
folders). Overrides, exclusions and manual entries apply straight away with `subwatch list`.

## Other commands

```bash
uv run subwatch scan --eml ~/Desktop/receipts   # read .eml files instead of a mailbox
uv run subwatch export csv -o subs.csv          # or json, ics
uv run subwatch reminders --dry-run             # show what would go into Reminders
uv run subwatch auth remove you@icloud.com
uv run subwatch forget                          # clear the cache
```

`--eml` needs no mailbox access at all: drag receipts from Apple Mail into a folder and point
subwatch at it.

## What's stored where

- `~/.subwatch/config.toml`: your settings.
- `~/.subwatch/cache.db`: for each matching email, the sender, subject, date, amount and dates
  found. No email bodies.
- `~/.subwatch/subscriptions.ics`: the calendar.
- Mail passwords: the macOS Keychain, under "subwatch".

Set `SUBWATCH_HOME` to keep these somewhere else.

## Status

Works on receipts in tests (46 of them) and on a folder of sample `.eml` files. Not yet run
against a real mailbox, so the first real scan is the real test; `subwatch explain` shows what
it read when something looks off.

Ideas for later: Gmail sign-in without an app password, reading Apple's receipts item by item,
converting everything to one currency, a small window like Segue's.

The known-services list and the idea started from
[inboxscan](https://pypi.org/project/inboxscan/) by Sravya Vedantham (MIT, see
`LICENSE-inboxscan`).
