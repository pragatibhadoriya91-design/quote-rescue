"""Gmail IMAP/SMTP connector with atomic .env management, login test, label listing & creation."""

import html
import os
from pathlib import Path
import re
import smtplib
import socket
import threading
from email.message import EmailMessage
from typing import Dict, List, Optional, Tuple

from dotenv import load_dotenv
from imap_tools import (
    AND,
    MailBox,
    MailboxFolderCreateError,
    MailboxFolderSelectError,
    MailboxLoginError,
)

IMAP_HOST = "imap.gmail.com"
SMTP_HOST = "smtp.gmail.com"
IMAP_TIMEOUT = 20
DEFAULT_LABEL = "QuoteRescue"

_ENV_LOCK = threading.Lock()


def get_env_path() -> Path:
    """Locate the project root .env file reliably regardless of current working directory."""
    module_dir = Path(__file__).resolve().parent  # my_project/ingestion
    candidates = [
        module_dir.parent.parent / ".env",  # <repo_root>/.env
        module_dir.parent / ".env",         # my_project/.env
        Path.cwd() / ".env",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return module_dir.parent.parent / ".env"


def load_project_env() -> Path:
    """Reload .env into os.environ so UI credential updates take effect immediately."""
    env_path = get_env_path()
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=True)
    return env_path


def _format_env_value(value: str) -> str:
    clean = str(value).replace("\r", "").replace("\n", "").strip()
    if not clean:
        return ""
    if any(ch in clean for ch in (" ", "#", "'", '"', "=", "$", ";")):
        escaped = clean.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return clean


def update_env_file(updates: Dict[str, str]) -> Path:
    """Atomically create or update keys in .env while preserving comments, BOM-safe, and other keys."""
    with _ENV_LOCK:
        env_path = get_env_path()
        env_path.parent.mkdir(parents=True, exist_ok=True)

        existing_lines: List[str] = []
        if env_path.exists():
            existing_lines = env_path.read_text(encoding="utf-8-sig").splitlines()

        remaining = {k: str(v).replace("\r", "").replace("\n", "").strip() for k, v in updates.items()}
        new_lines: List[str] = []

        for line in existing_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in line:
                new_lines.append(line)
                continue
            key = line.split("=", 1)[0].strip()
            if key in remaining:
                val = remaining.pop(key)
                new_lines.append(f"{key}={_format_env_value(val)}")
            else:
                new_lines.append(line)

        for key, val in remaining.items():
            new_lines.append(f"{key}={_format_env_value(val)}")

        content = "\n".join(new_lines) + "\n"
        tmp_path = env_path.with_suffix(".env.tmp")
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, env_path)

        for key, val in updates.items():
            os.environ[key] = str(val).replace("\r", "").replace("\n", "").strip()

        return env_path


def normalize_app_password(raw_password: str) -> str:
    """Strip spaces/tabs/newlines Google puts in displayed 16-char App Passwords."""
    return re.sub(r"\s+", "", raw_password or "")


def validate_label_name(label: str) -> str:
    clean = (label or "").strip()
    if not clean:
        raise ValueError("Label name cannot be empty.")
    if len(clean) > 100:
        raise ValueError("Label name must be 100 characters or fewer.")
    if any(ch in clean for ch in ('"', "\\", "\r", "\n", "\x00")):
        raise ValueError("Label name cannot contain quotes, backslashes, or line breaks.")
    return clean


def _friendly_gmail_error(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if isinstance(exc, MailboxLoginError) or "authenticationfailed" in low or "invalid credentials" in low:
        return (
            "Gmail rejected the login. Turn ON 2-Step Verification on your Google account, "
            "generate a 16-character App Password (myaccount.google.com/apppasswords), "
            "and use that App Password instead of your regular Gmail password."
        )
    if "application-specific password" in low or "web login required" in low:
        return (
            "Google requires an App Password for IMAP access. Create one at "
            "myaccount.google.com/apppasswords and paste the 16-character code."
        )
    if isinstance(exc, (socket.gaierror, TimeoutError, ConnectionError, OSError)):
        return f"Could not reach Gmail ({IMAP_HOST}). Check your internet connection or firewall. Details: {msg}"
    return msg


def _get_gmail_creds(
    email_user: Optional[str] = None,
    app_password: Optional[str] = None,
) -> Tuple[str, str]:
    load_project_env()
    user = (email_user if email_user is not None else os.getenv("GMAIL_ADDRESS", "")).strip()
    raw_pwd = app_password if app_password is not None else os.getenv("GMAIL_APP_PASSWORD", "")
    password = normalize_app_password(raw_pwd)
    if not user or not password:
        raise ValueError(
            "Gmail account is not connected yet. Enter your Gmail address and 16-character Google App Password "
            "under 'Connect Gmail Account' to save them to .env."
        )
    if "@" not in user:
        raise ValueError("Please enter a valid Gmail address (e.g., founder@gmail.com).")
    return user, password


def get_active_gmail_label() -> str:
    load_project_env()
    return (os.getenv("GMAIL_LABEL", DEFAULT_LABEL) or DEFAULT_LABEL).strip() or DEFAULT_LABEL


def get_gmail_status() -> Dict[str, object]:
    """Return safe account status metadata for UI display (NEVER exposes secrets)."""
    env_path = load_project_env()
    email_addr = os.getenv("GMAIL_ADDRESS", "").strip()
    has_pwd = bool(normalize_app_password(os.getenv("GMAIL_APP_PASSWORD", "")))
    label = (os.getenv("GMAIL_LABEL", DEFAULT_LABEL) or DEFAULT_LABEL).strip() or DEFAULT_LABEL
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    has_gemini = bool(gemini_key and gemini_key != "your_gemini_api_key_here")
    gemini_model = (os.getenv("GEMINI_MODEL", "gemini-3.8-flash") or "gemini-3.8-flash").strip()

    return {
        "configured": bool(email_addr and has_pwd),
        "email": email_addr,
        "label": label,
        "has_password": has_pwd,
        "has_gemini_key": has_gemini,
        "gemini_model": gemini_model,
        "env_path": str(env_path),
    }


def _extract_selectable_labels(mailbox: MailBox) -> List[str]:
    labels: List[str] = []
    for folder in mailbox.folder.list():
        flags = {str(f).lower() for f in (folder.flags or ())}
        if "\\noselect" in flags:
            continue
        name = str(folder.name).strip()
        if not name:
            continue
        labels.append(name)
    user_labels = sorted([l for l in labels if not l.startswith("[Gmail]") and l.upper() != "INBOX"], key=str.lower)
    sys_labels = [l for l in labels if l.upper() == "INBOX"] + sorted(
        [l for l in labels if l.startswith("[Gmail]")], key=str.lower
    )
    return user_labels + sys_labels


def _resolve_existing_label(available_labels: List[str], desired: str) -> Optional[str]:
    target = desired.strip().lower()
    for existing in available_labels:
        if existing.lower() == target:
            return existing
    return None


def test_gmail_connection(
    email_user: Optional[str] = None,
    app_password: Optional[str] = None,
) -> Dict[str, object]:
    """Verify IMAP login without selecting a custom folder, and return available labels."""
    user, password = _get_gmail_creds(email_user, app_password)
    try:
        with MailBox(IMAP_HOST, timeout=IMAP_TIMEOUT).login(user, password) as mailbox:
            labels = _extract_selectable_labels(mailbox)
        return {"ok": True, "email": user, "labels": labels}
    except Exception as exc:
        raise ValueError(_friendly_gmail_error(exc)) from exc


def list_gmail_labels(
    email_user: Optional[str] = None,
    app_password: Optional[str] = None,
) -> List[str]:
    result = test_gmail_connection(email_user, app_password)
    return list(result["labels"])


def ensure_gmail_label(
    label: str,
    email_user: Optional[str] = None,
    app_password: Optional[str] = None,
) -> Dict[str, object]:
    """Verify login, check if label exists (case-insensitive), or create it in one IMAP session."""
    clean_label = validate_label_name(label)
    user, password = _get_gmail_creds(email_user, app_password)
    try:
        with MailBox(IMAP_HOST, timeout=IMAP_TIMEOUT).login(user, password) as mailbox:
            labels = _extract_selectable_labels(mailbox)
            matched = _resolve_existing_label(labels, clean_label)
            if matched:
                return {"label": matched, "created": False, "labels": labels}

            try:
                mailbox.folder.create(clean_label)
            except MailboxFolderCreateError as create_exc:
                labels_after = _extract_selectable_labels(mailbox)
                matched_after = _resolve_existing_label(labels_after, clean_label)
                if matched_after:
                    return {"label": matched_after, "created": False, "labels": labels_after}
                raise ValueError(f"Could not create Gmail label '{clean_label}': {create_exc}") from create_exc

            labels_after = _extract_selectable_labels(mailbox)
            final_name = _resolve_existing_label(labels_after, clean_label) or clean_label
            return {"label": final_name, "created": True, "labels": labels_after}
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(_friendly_gmail_error(exc)) from exc


def disconnect_gmail() -> Path:
    """Remove stored Gmail credentials from .env and running environment."""
    return update_env_file({
        "GMAIL_ADDRESS": "",
        "GMAIL_APP_PASSWORD": "",
    })


def _html_to_plain(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw_html or "")
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p\s*>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())


def read_emails(
    label: Optional[str] = None,
    limit: int = 20,
    unread_only: bool = False,
    create_if_missing: bool = False,
) -> List[dict]:
    """Fetch emails and ALL PDF attachments strictly from the specified Gmail label."""
    email_user, app_password = _get_gmail_creds()
    desired_label = validate_label_name(label or get_active_gmail_label())
    criteria = AND(seen=False) if unread_only else AND(all=True)
    emails: List[dict] = []

    try:
        with MailBox(IMAP_HOST, timeout=IMAP_TIMEOUT).login(email_user, app_password) as mailbox:
            available = _extract_selectable_labels(mailbox)
            actual_label = _resolve_existing_label(available, desired_label)

            if not actual_label:
                if create_if_missing:
                    mailbox.folder.create(desired_label)
                    return []
                raise ValueError(
                    f"Gmail label '{desired_label}' was not found in {email_user}. "
                    f"Click 'Add / Create Label' to create it automatically, or pick an existing label."
                )

            try:
                mailbox.folder.set(actual_label)
            except MailboxFolderSelectError as sel_exc:
                raise ValueError(f"Could not open Gmail label '{actual_label}': {sel_exc}") from sel_exc

            for msg in mailbox.fetch(criteria, limit=limit, reverse=True, mark_seen=False):
                raw_msg_id = msg.headers.get("message-id")
                raw_mid_str = raw_msg_id[0] if isinstance(raw_msg_id, tuple) else raw_msg_id
                message_id = str(raw_mid_str).strip() or None if raw_mid_str else None

                pdf_attachments = [
                    {"filename": Path(att.filename).name, "bytes": att.payload}
                    for att in (msg.attachments or [])
                    if att.filename and att.filename.lower().endswith(".pdf") and att.payload
                ]

                from_email = (msg.from_values.email if msg.from_values else "") or msg.from_ or "unknown"
                from_name = (msg.from_values.name if msg.from_values else "") or from_email
                to_list = [addr for addr in (msg.to or ()) if addr]
                is_sent_by_owner = from_email.strip().lower() == email_user.strip().lower()

                body_text = (msg.text or "").strip()
                if not body_text and msg.html:
                    body_text = _html_to_plain(msg.html)

                emails.append({
                    "source": f"gmail:{actual_label}",
                    "uid": str(msg.uid),
                    "client_name": (to_list[0].split("@")[0] if (is_sent_by_owner and to_list) else from_name) or "unknown",
                    "client_email": (to_list[0] if (is_sent_by_owner and to_list) else from_email) or "unknown",
                    "from_email": from_email,
                    "to_emails": to_list,
                    "is_sent_by_owner": is_sent_by_owner,
                    "subject": msg.subject or "(No Subject)",
                    "issue_date": msg.date.date().isoformat() if msg.date else "",
                    "validity_days": 30,
                    "quoted_total": 0,
                    "email_body": body_text,
                    "message_id": message_id,
                    "attachments": pdf_attachments,
                })
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(_friendly_gmail_error(exc)) from exc

    return emails


def reply_to_email(
    target_email: dict,
    reply_body: str,
    label: Optional[str] = None,
    mark_as_read: bool = True,
) -> None:
    """Send a threaded reply via Gmail SMTP ONLY after explicit Human Gate #2 approval."""
    email_user, app_password = _get_gmail_creds()
    target_label = (label or get_active_gmail_label()).strip()

    recipient = (target_email.get("client_email") or "").strip()
    if not recipient or "@" not in recipient:
        raise ValueError("Cannot send reply: recipient email address is missing or invalid.")

    reply = EmailMessage()
    reply["From"] = email_user
    reply["To"] = recipient

    subject = (target_email.get("subject") or "Quote Follow-Up").strip()
    reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"

    if target_email.get("message_id"):
        reply["In-Reply-To"] = target_email["message_id"]
        reply["References"] = target_email["message_id"]

    reply.set_content(reply_body)

    try:
        with smtplib.SMTP_SSL(SMTP_HOST, 465, timeout=IMAP_TIMEOUT) as smtp:
            smtp.login(email_user, app_password)
            smtp.send_message(reply)
    except Exception as exc:
        raise ValueError(f"SMTP send failed: {_friendly_gmail_error(exc)}") from exc

    if mark_as_read and target_label and target_email.get("uid"):
        try:
            with MailBox(IMAP_HOST, timeout=IMAP_TIMEOUT).login(email_user, app_password) as mailbox:
                available = _extract_selectable_labels(mailbox)
                actual_label = _resolve_existing_label(available, target_label)
                if actual_label:
                    mailbox.folder.set(actual_label)
                    mailbox.flag(str(target_email["uid"]), r"\Seen", True)
        except Exception:
            pass