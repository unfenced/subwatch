from datetime import date
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone


def make_email(
    sender: str,
    subject: str,
    sent: date,
    text: str | None = None,
    html: str | None = None,
    msg_id: str | None = None,
) -> bytes:
    m = EmailMessage()
    m["From"] = sender
    m["To"] = "me@example.com"
    m["Subject"] = subject
    m["Date"] = format_datetime(datetime(sent.year, sent.month, sent.day, 10, 0, tzinfo=timezone.utc))
    m["Message-ID"] = msg_id or f"<{abs(hash((sender, subject, sent)))}@test>"
    if text is not None:
        m.set_content(text)
        if html is not None:
            m.add_alternative(html, subtype="html")
    elif html is not None:
        m.set_content(html, subtype="html")
    else:
        m.set_content("")
    return m.as_bytes()
