import email
import email.message
import email.utils
import imaplib
import os
from email.header import decode_header
from pathlib import Path
from typing import List, Dict, Any
import pandas as pd
from dotenv import load_dotenv

load_dotenv()


def _decode_mime_header(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    decoded = []
    for part, enc in parts:
        if isinstance(part, bytes):
            decoded.append(part.decode(enc or "utf-8", errors="ignore"))
        else:
            decoded.append(part)
    return "".join(decoded)


def _extract_email_body_and_pdfs(msg: email.message.Message) -> tuple[str, List[Dict[str, Any]]]:
    body_parts = []
    pdf_attachments = []

    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            disposition = str(part.get("Content-Disposition") or "")
            filename = part.get_filename()

            if filename and filename.lower().endswith(".pdf"):
                payload = part.get_payload(decode=True)
                if payload:
                    pdf_attachments.append({"filename": _decode_mime_header(filename), "bytes": payload})
            elif content_type == "text/plain" and "attachment" not in disposition:
                payload = part.get_payload(decode=True)
                if payload:
                    body_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="ignore"))
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            body_parts.append(payload.decode(msg.get_content_charset() or "utf-8", errors="ignore"))

    return "\n".join(body_parts).strip(), pdf_attachments


def fetch_gmail_quoterescue_emails(limit: int = 20) -> List[Dict[str, Any]]:
    """
    Connects over SSL to imap.gmail.com using GMAIL_ADDRESS & GMAIL_APP_PASSWORD
    and reads ONLY the 'QuoteRescue' label (never the main INBOX).
    """
    gmail_user = os.getenv("GMAIL_ADDRESS", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_user or not gmail_pass:
        raise ValueError("GMAIL_ADDRESS and GMAIL_APP_PASSWORD must be set in .env to sync Gmail.")

    mail = imaplib.IMAP4_SSL("imap.gmail.com")
    mail.login(gmail_user, gmail_pass)

    status, _ = mail.select('"QuoteRescue"', readonly=True)
    if status != "OK":
        mail.logout()
        raise ValueError("Gmail label 'QuoteRescue' not found. Please create it in Gmail first.")

    _, data = mail.search(None, "ALL")
    msg_ids = data[0].split()[-limit:]
    results = []

    for msg_id in reversed(msg_ids):
        _, msg_data = mail.fetch(msg_id, "(RFC822)")
        raw_bytes = msg_data[0][1]
        msg = email.message_from_bytes(raw_bytes)
        body, pdfs = _extract_email_body_and_pdfs(msg)

        results.append({
            "source": "gmail_quoterescue",
            "client_name": _decode_mime_header(msg.get("From", "unknown")).split("<")[0].strip() or "unknown",
            "client_email": email.utils.parseaddr(msg.get("From", ""))[1] or "unknown",
            "subject": _decode_mime_header(msg.get("Subject", "(No Subject)")),
            "issue_date": "",
            "validity_days": 30,
            "quoted_total": 0,
            "email_body": body,
            "attachments": pdfs,
        })

    mail.logout()
    return results


def parse_eml_bytes(raw_bytes: bytes, filename: str = "uploaded.eml") -> Dict[str, Any]:
    msg = email.message_from_bytes(raw_bytes)
    body, pdfs = _extract_email_body_and_pdfs(msg)
    return {
        "source": filename,
        "client_name": _decode_mime_header(msg.get("From", "unknown")).split("<")[0].strip() or "unknown",
        "client_email": email.utils.parseaddr(msg.get("From", ""))[1] or "unknown",
        "subject": _decode_mime_header(msg.get("Subject", filename)),
        "issue_date": "",
        "validity_days": 30,
        "quoted_total": 0,
        "email_body": body,
        "attachments": pdfs,
    }


def load_emails_csv(csv_source: Path | Any) -> List[Dict[str, Any]]:
    df = pd.read_csv(csv_source).fillna("")
    records = []
    for _, row in df.iterrows():
        records.append({
            "source": "csv_import",
            "case_id": str(row.get("case_id", "")),
            "client_name": str(row.get("client_name", "unknown")),
            "client_email": str(row.get("client_email", "unknown")),
            "subject": str(row.get("subject", "(No Subject)")),
            "issue_date": str(row.get("issue_date", "")),
            "validity_days": int(row.get("validity_days", 30) or 30),
            "quoted_total": float(row.get("quoted_total", 0) or 0),
            "attachment_file": str(row.get("attachment_file", "")),
            "email_body": str(row.get("email_body", "")),
            "attachments": [],
        })
    return records