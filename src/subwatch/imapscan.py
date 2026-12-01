"""Read matching emails over IMAP, read-only, and only ones not read before."""
from __future__ import annotations

import imaplib
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from .config import Account, Config
from .emailparse import parse_message
from .store import Store

_MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_SKIP_FLAGS = {b"\\noselect", b"\\trash", b"\\junk", b"\\drafts", b"\\sent"}
_SKIP_NAMES = re.compile(
    r"trash|junk|spam|deleted|draft|sent|bin\b|papirkurv|uønsket|kladder|sendt|"
    r"prullenbak|ongewenst|concepten|verzonden|verwijderd",
    re.I,
)
_LIST_RE = re.compile(rb'\((?P<flags>[^)]*)\) (?P<delim>"[^"]*"|NIL) (?P<name>.+)')
_UID_RE = re.compile(rb"UID (\d+)")


@dataclass
class ScanStats:
    folders: int = 0
    matched: int = 0
    new: int = 0
    receipts: int = 0


def imap_date(d: date) -> str:
    return f"{d.day:02d}-{_MONTH_ABBR[d.month - 1]}-{d.year}"


def _quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def list_folders(M: imaplib.IMAP4, wanted: list[str]) -> list[str]:
    if "*" not in wanted:
        return wanted
    typ, data = M.list()
    out = []
    for line in data or []:
        if not isinstance(line, bytes):
            continue
        m = _LIST_RE.match(line)
        if not m:
            continue
        flags = {f.lower() for f in m.group("flags").split()}
        name = m.group("name").decode("utf-8", "replace").strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        if flags & _SKIP_FLAGS or _SKIP_NAMES.search(name):
            continue
        out.append(name)
    return out


def search(M: imaplib.IMAP4, since: date, field: str, value: str) -> set[int]:
    try:
        if value.isascii():
            typ, data = M.uid("SEARCH", "SINCE", imap_date(since), field, _quote(value))
        else:
            M.literal = value.encode("utf-8")
            typ, data = M.uid("SEARCH", "CHARSET", "UTF-8", "SINCE", imap_date(since), field)
    except imaplib.IMAP4.error:
        return set()
    if typ != "OK" or not data or not data[0]:
        return set()
    return {int(x) for x in data[0].split()}


def fetch(M: imaplib.IMAP4, uids: list[int]) -> list[tuple[int, bytes]]:
    """Fetch whole messages without marking them read (BODY.PEEK)."""
    typ, data = M.uid("FETCH", ",".join(map(str, uids)), "(UID BODY.PEEK[])")
    if typ != "OK":
        return []
    out = []
    for i, item in enumerate(data):
        if not isinstance(item, tuple):
            continue
        m = _UID_RE.search(item[0])
        if not m and i + 1 < len(data) and isinstance(data[i + 1], bytes):
            m = _UID_RE.search(data[i + 1])  # some servers (iCloud) put UID after the body
        if m:
            out.append((int(m.group(1)), item[1]))
    return out


def scan_account(
    acct: Account,
    password: str,
    cfg: Config,
    store: Store,
    since: date,
    log: Callable[[str], None] = print,
) -> ScanStats:
    stats = ScanStats()
    with imaplib.IMAP4_SSL(acct.imap_host, acct.imap_port, timeout=60) as M:
        M.login(acct.login, password)
        for folder in list_folders(M, acct.folders):
            typ, _ = M.select(_quote(folder), readonly=True)
            if typ != "OK":
                log(f"  skipped folder {folder} (couldn't open it)")
                continue
            stats.folders += 1
            _, v = M.response("UIDVALIDITY")
            uidvalidity = (v[0] or b"").decode() if v and v[0] else "0"

            uids: set[int] = set()
            for kw in cfg.subject_keywords:
                uids |= search(M, since, "SUBJECT", kw)
            for sender in cfg.include_senders:
                uids |= search(M, since, "FROM", sender)
            stats.matched += len(uids)
            new = sorted(uids - store.seen_uids(acct.email, folder, uidvalidity))
            stats.new += len(new)
            if new:
                log(f"  {folder}: {len(uids)} matching emails, reading {len(new)} new")
            for i in range(0, len(new), 25):
                batch = new[i : i + 25]
                for uid, raw in fetch(M, batch):
                    r = parse_message(raw, acct.email, cfg.kr_currency)
                    if r:
                        store.save(r)
                        stats.receipts += 1
                store.mark_seen(acct.email, folder, uidvalidity, batch)
    return stats


def scan_files(paths: list[Path], cfg: Config, store: Store) -> ScanStats:
    """Read .eml files (drag emails out of Apple Mail into a folder) instead of a mailbox."""
    stats = ScanStats()
    files = [p for path in paths for p in (sorted(path.rglob("*.eml")) if path.is_dir() else [path])]
    stats.matched = stats.new = len(files)
    for f in files:
        r = parse_message(f.read_bytes(), "files", cfg.kr_currency)
        if r:
            store.save(r)
            stats.receipts += 1
    store.commit()
    return stats
