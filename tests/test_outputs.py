from datetime import date

from subwatch.config import Config, TEMPLATE, load
from subwatch.detect import ACTIVE, TRIAL, Subscription
from subwatch.imapscan import fetch, imap_date, list_folders
from subwatch.outputs import reminders_script, report, to_ics

TODAY = date(2026, 12, 1)
SUBS = [
    Subscription("netflix.com", "Netflix", ACTIVE, 99.0, "DKK", "monthly", "3 charges",
                 date(2026, 11, 10), date(2026, 12, 10), "https://www.netflix.com/cancelplan"),
    Subscription("readwise.io", "Readwise, \"Pro\"; beta", TRIAL, next_date=date(2026, 12, 20)),
]


def test_ics_has_events_alarms_and_recurrence():
    ics = to_ics(SUBS, [7, 1])
    assert ics.count("BEGIN:VEVENT") == 2
    assert "DTSTART;VALUE=DATE:20261210" in ics
    assert "RRULE:FREQ=MONTHLY" in ics and ics.count("RRULE") == 1  # trials don't repeat
    assert "TRIGGER:-P6DT15H" in ics and "TRIGGER:-P0DT15H" in ics
    assert 'Readwise\\, "Pro"\\; beta' in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))


def test_report_sections_and_totals():
    text = report(SUBS, TODAY)
    assert "Coming up" in text and "in 9 d" in text and "trial ends" in text
    assert "Per month, yearly plans spread out: 99.00 DKK" in text


def test_reminders_script_escapes_and_dates():
    script = reminders_script(SUBS, 7, TODAY)
    assert "set day of d to 3" in script  # 10 Dec minus 7 days
    assert 'Readwise, \\"Pro\\"; beta' in script
    assert "delete (every reminder of L whose completed is false" in script


def test_imap_date_is_english_regardless_of_locale():
    assert imap_date(date(2025, 3, 5)) == "05-Mar-2025"


class FakeIMAP:
    def __init__(self, list_lines=None, fetch_data=None):
        self._list, self._fetch = list_lines, fetch_data

    def list(self):
        return "OK", self._list

    def uid(self, *args):
        return "OK", self._fetch


def test_list_folders_skips_trash_and_sent():
    M = FakeIMAP(list_lines=[
        b'(\\HasNoChildren) "/" "INBOX"',
        b'(\\HasNoChildren \\Trash) "/" "Deleted Messages"',
        b'(\\HasNoChildren \\Sent) "/" "Sent Messages"',
        b'(\\HasNoChildren) "/" "Archive"',
        b'(\\HasNoChildren) "/" Kvitteringer',
        b'(\\HasNoChildren) "/" "Junk"',
    ])
    assert list_folders(M, ["*"]) == ["INBOX", "Archive", "Kvitteringer"]
    assert list_folders(M, ["INBOX"]) == ["INBOX"]


def test_fetch_finds_uid_before_or_after_body():
    M = FakeIMAP(fetch_data=[
        (b"1 (UID 41 BODY[] {5}", b"hello"), b")",
        (b"2 (BODY[] {5}", b"world"), b" UID 42)",
    ])
    assert fetch(M, [41, 42]) == [(41, b"hello"), (42, b"world")]


def test_template_config_loads(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text(TEMPLATE)
    cfg = load(p)
    assert cfg.accounts[0].imap_host == "imap.mail.me.com"
    assert "kvittering" in cfg.subject_keywords and "uber.com" in cfg.exclude_senders


def test_criteria_add_to_defaults(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[criteria]\nsubject_keywords = ["bon"]\nexclude_senders = ["Bol.com"]\n')
    cfg = load(p)
    assert "bon" in cfg.subject_keywords and "receipt" in cfg.subject_keywords
    assert "bol.com" in cfg.exclude_senders
    assert Config().accounts == []
