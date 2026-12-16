import os
import smtplib
from email.message import EmailMessage
from dotenv import load_dotenv
from imap_tools import MailBox, AND

load_dotenv()

IMAP_HOST = "imap.gmail.com"
SMTP_HOST = "smtp.gmail.com"


def _get_gmail_creds() -> tuple[str, str]:
    user = os.getenv("GMAIL_ADDRESS", "").strip()
    password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not user or not password:
        raise ValueError("Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD in your .env file first.")
    return user, password


def read_emails(label: str = "QuoteRescue", limit: int = 20, unread_only: bool = False) -> list[dict]:
    """Fetches emails and PDF attachments strictly from the specified Gmail label."""
    email_user, app_password = _get_gmail_creds()
    criteria = AND(seen=False) if unread_only else AND(all=True)
    emails = []

    with MailBox(IMAP_HOST).login(email_user, app_password, initial_folder=label) as mailbox:
        for msg in mailbox.fetch(criteria, limit=limit, reverse=True, mark_seen=False):
            raw_msg_id = msg.headers.get("message-id")
            message_id = raw_msg_id[0] if isinstance(raw_msg_id, tuple) else raw_msg_id

            pdf_attachments = [
                {"filename": att.filename, "bytes": att.payload}
                for att in msg.attachments
                if att.filename and att.filename.lower().endswith(".pdf")
            ]

            emails.append({
                "source": "gmail_quoterescue",
                "uid": str(msg.uid),
                "client_name": (msg.from_values.name if msg.from_values else "") or msg.from_ or "unknown",
                "client_email": (msg.from_values.email if msg.from_values else "") or msg.from_ or "unknown",
                "subject": msg.subject or "(No Subject)",
                "issue_date": msg.date.date().isoformat() if msg.date else "",
                "validity_days": 30,
                "quoted_total": 0,
                "email_body": msg.text or msg.html or "",
                "message_id": message_id,
                "attachments": pdf_attachments,
            })

    return emails


def reply_to_email(target_email: dict, reply_body: str, label: str = "QuoteRescue", mark_as_read: bool = True) -> None:
    """Sends a threaded reply ONLY after explicit Human Gate #2 approval."""
    email_user, app_password = _get_gmail_creds()
    reply = EmailMessage()
    reply["From"] = email_user
    reply["To"] = target_email["client_email"]

    subject = target_email.get("subject", "Quote Follow-Up")
    reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"

    if target_email.get("message_id"):
        reply["In-Reply-To"] = target_email["message_id"]
        reply["References"] = target_email["message_id"]

    reply.set_content(reply_body)

    with smtplib.SMTP_SSL(SMTP_HOST, 465) as smtp:
        smtp.login(email_user, app_password)
        smtp.send_message(reply)

    if mark_as_read and label and target_email.get("uid"):
        with MailBox(IMAP_HOST).login(email_user, app_password, initial_folder=label) as mailbox:
            mailbox.flag(target_email["uid"], r"\Seen", True)