"""subwatch: find your subscriptions in your email and get reminded before they renew."""
from __future__ import annotations

import argparse
import imaplib
import socket
import sys
from datetime import date
from pathlib import Path

from . import __version__, config, keychain, outputs
from .detect import add_period, detect, find
from .imapscan import scan_account, scan_files
from .store import Store


def _store() -> Store:
    return Store(config.home() / "cache.db")


def _load() -> config.Config:
    try:
        return config.load()
    except config.ConfigError as e:
        sys.exit(f"Config problem: {e}")


def _ics_path() -> Path:
    return config.home() / "subscriptions.ics"


def _finish(cfg: config.Config, store: Store, args) -> None:
    today = date.today()
    subs = detect(store.receipts(), cfg, today)
    print()
    print(outputs.report(subs, today, show_keys=getattr(args, "keys", False)))
    if not getattr(args, "no_calendar", False):
        path = _ics_path()
        path.write_text(outputs.to_ics(subs, cfg.remind_days_before))
        print(f"\nCalendar file: {path}")
    if getattr(args, "reminders", False):
        _reminders(subs, cfg, today)


def _reminders(subs, cfg, today, dry_run: bool = False) -> None:
    days = max(cfg.remind_days_before) if cfg.remind_days_before else 7
    script = outputs.reminders_script(subs, days, today)
    if dry_run:
        print(script)
        return
    ok, msg = outputs.sync_reminders(script)
    if ok:
        print(f'Apple Reminders: updated the "{outputs.REMINDERS_LIST}" list.')
    else:
        print(f"Apple Reminders didn't accept the update: {msg}\n"
              "If macOS asked for permission, allow it under System Settings → Privacy & Security → Automation.")


# ---------------------------------------------------------------- commands


def cmd_init(args) -> None:
    path = config.home() / "config.toml"
    if path.exists() and not args.force:
        print(f"{path} already exists; edit it, or run `subwatch init --force` to start over.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    text = config.TEMPLATE
    if args.email:
        text = text.replace('email = "you@icloud.com"', f'email = "{args.email}"', 1)
    path.write_text(text)
    print(f"Wrote {path}")
    print("Next: add your mail password with `subwatch auth add <email>`, then run `subwatch scan`.")


def cmd_auth(args) -> None:
    if args.action == "add":
        if keychain.store(args.email):
            print(f"Saved in the Keychain (service \"{keychain.SERVICE}\", account {args.email}).")
    elif args.action == "remove":
        print("Removed." if keychain.remove(args.email) else "Nothing to remove.")


def cmd_scan(args) -> None:
    cfg = _load()
    store = _store()
    if args.rescan:
        store.forget()
    if args.eml:
        st = scan_files([Path(p).expanduser() for p in args.eml], cfg, store)
        print(f"Read {st.new} email files; {st.receipts} had a charge, renewal date or trial in them.")
        _finish(cfg, store, args)
        return
    if not cfg.accounts:
        sys.exit(f"No mail accounts set up yet. Run `subwatch init --email you@example.com` "
                 f"and edit {config.home() / 'config.toml'}.")
    since = add_period(date.today(), "monthly", -cfg.lookback_months)
    for acct in cfg.accounts:
        if args.account and args.account.lower() != acct.email.lower():
            continue
        password = keychain.get(acct.email)
        if not password:
            print(f"{acct.email}: no password saved. Run `subwatch auth add {acct.email}`.")
            continue
        print(f"{acct.email} ({acct.imap_host}): searching mail since {since}…")
        try:
            st = scan_account(acct, password, cfg, store, since)
        except imaplib.IMAP4.error as e:
            print(f"  login or search failed: {e}\n"
                  "  For iCloud and Gmail you need an app-specific password, not your normal one.")
            continue
        except (OSError, socket.timeout) as e:
            print(f"  couldn't reach {acct.imap_host}: {e}")
            continue
        print(f"  {st.folders} folder(s), {st.matched} matching emails, {st.new} new, "
              f"{st.receipts} with a charge, renewal date or trial.")
    _finish(cfg, store, args)


def cmd_list(args) -> None:
    cfg = _load()
    args.no_calendar = True
    _finish(cfg, _store(), args)


def cmd_explain(args) -> None:
    cfg = _load()
    subs = detect(_store().receipts(), cfg)
    hits = find(subs, args.name)
    if not hits:
        sys.exit(f"Nothing matches \"{args.name}\". `subwatch list --keys` shows names and keys.")
    for s in hits:
        print(outputs.explain(s))
        print()


def cmd_export(args) -> None:
    cfg = _load()
    subs = detect(_store().receipts(), cfg)
    if args.format == "ics":
        text = outputs.to_ics(subs, cfg.remind_days_before)
    elif args.format == "csv":
        text = outputs.to_csv(subs)
    else:
        text = outputs.to_json(subs)
    if args.output:
        Path(args.output).expanduser().write_text(text)
        print(f"Wrote {args.output}")
    else:
        sys.stdout.write(text)


def cmd_reminders(args) -> None:
    cfg = _load()
    today = date.today()
    _reminders(detect(_store().receipts(), cfg, today), cfg, today, dry_run=args.dry_run)


def cmd_forget(args) -> None:
    _store().forget(args.account)
    print("Forgot what was read; the next scan reads everything again.")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="subwatch", description=__doc__)
    p.add_argument("--version", action="version", version=f"subwatch {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create the settings file")
    s.add_argument("--email", help="your email address, filled into the settings")
    s.add_argument("--force", action="store_true", help="overwrite existing settings")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("auth", help="save or remove a mail password in the macOS Keychain")
    s.add_argument("action", choices=["add", "remove"])
    s.add_argument("email")
    s.set_defaults(func=cmd_auth)

    s = sub.add_parser("scan", help="read new matching emails, then show what's coming up")
    s.add_argument("--account", help="only this email account")
    s.add_argument("--eml", nargs="+", metavar="PATH", help="read .eml files or folders instead of a mailbox")
    s.add_argument("--rescan", action="store_true", help="read everything again, not just new emails")
    s.add_argument("--reminders", action="store_true", help="also update the Subscriptions list in Apple Reminders")
    s.add_argument("--no-calendar", action="store_true", help="don't write the calendar file")
    s.add_argument("--keys", action="store_true", help="show the key of each subscription (for overrides)")
    s.set_defaults(func=cmd_scan)

    s = sub.add_parser("list", help="show what's coming up, without reading mail")
    s.add_argument("--keys", action="store_true", help="show the key of each subscription (for overrides)")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("explain", help="show the emails behind one subscription")
    s.add_argument("name")
    s.set_defaults(func=cmd_explain)

    s = sub.add_parser("export", help="write subscriptions as ics, csv or json")
    s.add_argument("format", choices=["ics", "csv", "json"])
    s.add_argument("-o", "--output", help="file to write (default: print)")
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("reminders", help="update the Subscriptions list in Apple Reminders")
    s.add_argument("--dry-run", action="store_true", help="print the AppleScript instead of running it")
    s.set_defaults(func=cmd_reminders)

    s = sub.add_parser("forget", help="forget what was read (all accounts, or one)")
    s.add_argument("--account")
    s.set_defaults(func=cmd_forget)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
