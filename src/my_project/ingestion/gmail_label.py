import smtplib
from email.message import EmailMessage
from imap_tools import MailBox, AND

EMAIL_USER = "your_email@gmail.com"
APP_PASSWORD = "xxxx xxxx xxxx xxxx"  # 16-char Google App Password


def read_emails(label: str, limit: int = 10, unread_only: bool = False) -> list[dict]:
    """Fetches emails from a specific Gmail label and returns them as clean dicts."""
    criteria = AND(seen=False) if unread_only else AND(all=True)
    emails = []

    with MailBox("https://gmail.com").login(EMAIL_USER, APP_PASSWORD, initial_folder=label) as mailbox:
        for msg in mailbox.fetch(criteria, limit=limit, reverse=True, mark_seen=False):
            # Extract Message-ID for proper Gmail reply threading
            raw_msg_id = msg.headers.get("message-id")
            message_id = raw_msg_id[0] if isinstance(raw_msg_id, tuple) else raw_msg_id

            emails.append({
                "uid": msg.uid,
                "from": msg.from_,
                "subject": msg.subject,
                "date": msg.date,
                "body": msg.text or msg.html,
                "message_id": message_id,
            })

    return emails


def reply_to_email(target_email: dict, reply_body: str, label: str | None = None, mark_as_read: bool = True):
    """Sends a threaded reply to an email dict returned by read_emails()."""
    reply = EmailMessage()
    reply["From"] = EMAIL_USER
    reply["To"] = target_email["from"]

    subject = target_email["subject"]
    reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"

    # Attach threading headers so Gmail groups it in the same conversation
    if target_email.get("message_id"):
        reply["In-Reply-To"] = target_email["message_id"]
        reply["References"] = target_email["message_id"]

    reply.set_content(reply_body)

    # Send via Gmail SMTP
    with smtplib.SMTP_SSL("https://gmail.com", 465) as smtp:
        smtp.login(EMAIL_USER, APP_PASSWORD)
        smtp.send_message(reply)

    # Optionally mark the original email as Read in Gmail
    if mark_as_read and label and target_email.get("uid"):
        with MailBox("https://gmail.com").login(EMAIL_USER, APP_PASSWORD, initial_folder=label) as mailbox:
            mailbox.flag(target_email["uid"], r"\Seen", True)


# --- Example Usage ---
if __name__ == "__main__":
    TARGET_LABEL = "Work"

    # 1. Read emails
    fetched_emails = read_emails(label=TARGET_LABEL, limit=5, unread_only=True)

    # 2. Filter/select whichever ones you want (e.g., matching a keyword)
    for mail in fetched_emails:
        if "invoice" in mail["subject"].lower():
            print(f"Replying to: {mail['subject']} from {mail['from']}")
            
            # 3. Reply to the selected email
            reply_to_email(
                target_email=mail,
                reply_body="Received, thank you! We will process this shortly.",
                label=TARGET_LABEL,
                mark_as_read=True,
            )