import os
import smtplib
from email.message import EmailMessage
from imap_tools import MailBox, AND
from my_project.schemas.schemas import GmailEmail, GmailEmailWithAttachments, ReplyRequest

# Load credentials from .env file
EMAIL_USER = os.getenv("GMAIL_ADDRESS", "your_email@gmail.com")
APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "xxxx xxxx xxxx xxxx")


def read_emails(label: str, limit: int = 10, unread_only: bool = False) -> list[GmailEmail]:
    """Fetches emails from a specific Gmail label and returns them as clean dicts."""
    criteria = AND(seen=False) if unread_only else AND(all=True)
    emails = []

    # Use imap.gmail.com for IMAP access
    with MailBox("imap.gmail.com").login(EMAIL_USER, APP_PASSWORD, initial_folder=label) as mailbox:
        for msg in mailbox.fetch(criteria, limit=limit, reverse=True, mark_seen=False):
            # Extract Message-ID for proper Gmail reply threading
            raw_msg_id = msg.headers.get("message-id")
            message_id = raw_msg_id[0] if isinstance(raw_msg_id, tuple) else raw_msg_id

            # Extract email address from tuple (name, address) returned by imap_tools
            from_address = msg.from_[1] if isinstance(msg.from_, tuple) else str(msg.from_)
            
            emails.append(
                GmailEmail(
                    uid=str(msg.uid),  # IMAP UID is string type
                    from_email=from_address,
                    subject=msg.subject,
                    date=msg.date,
                    body=msg.text or msg.html,
                    message_id=message_id,
                ))

    return emails


def extract_pdf_attachments(msg_obj, save_dir: str = "my_project/database/attachments") -> list[str]:
    """Extract PDF attachments from email and read text content using pypdf.
    
    Returns list of saved file paths for extracted PDFs.
    """
    import os
    from pathlib import Path
    
    # Ensure directory exists
    save_path = Path(save_dir)
    save_path.mkdir(parents=True, exist_ok=True)
    
    pdf_paths = []
    
    # Parse email parts to find attachments
    raw_email = msg_obj.raw_message if hasattr(msg_obj, 'raw_message') else msg_obj
    
    for part in raw_email.walk():
        content_type = part.content_type
        filename = part.filename
        
        if content_type == "application/pdf" and filename:
            # Generate unique filename with email UID prefix
            safe_uid = str(msg_obj.uid)[:8] if msg_obj.uid else "attachment"
            safe_filename = f"{safe_uid}_{filename}"
            
            file_path = save_path / safe_filename
            
            # Save PDF attachment
            with open(file_path, 'wb') as f:
                f.write(part.payload)
            
            pdf_paths.append(str(file_path))
    
    return pdf_paths


def read_pdf_text(pdf_path: str) -> str:
    """Read text content from a PDF file using pypdf.
    
    Args:
        pdf_path: Path to the PDF file
        
    Returns:
        Extracted text as string, or empty string if extraction fails
    """
    try:
        from pypdf import PdfReader
        
        reader = PdfReader(pdf_path)
        text_parts = []
        
        for page in reader.pages:
            page_text = page.extract_text()
            if page_text:
                text_parts.append(page_text)
        
        return "\n".join(text_parts)
    except Exception as e:
        print(f"Error reading PDF {pdf_path}: {e}")
        return ""


def read_emails_with_attachments(label: str, limit: int = 10, unread_only: bool = False) -> list[GmailEmailWithAttachments]:
    """Fetches emails from a specific Gmail label with their PDF attachments.
    
    Returns list of GmailEmail objects with extracted PDF paths attached.
    """
    criteria = AND(seen=False) if unread_only else AND(all=True)
    emails_with_attachments = []

    # Use imap.gmail.com for IMAP access
    with MailBox("imap.gmail.com").login(EMAIL_USER, APP_PASSWORD, initial_folder=label) as mailbox:
        for msg in mailbox.fetch(criteria, limit=limit, reverse=True, mark_seen=False):
            # Extract Message-ID for proper Gmail reply threading
            raw_msg_id = msg.headers.get("message-id")
            message_id = raw_msg_id[0] if isinstance(raw_msg_id, tuple) else raw_msg_id

            # Extract email address from tuple (name, address) returned by imap_tools
            from_address = msg.from_[1] if isinstance(msg.from_, tuple) else str(msg.from_)
            
            # Extract PDF attachments
            pdf_paths = extract_pdf_attachments(msg, save_dir="my_project/database/attachments")
            
            emails_with_attachments.append(
                GmailEmailWithAttachments(
                    uid=str(msg.uid),  # IMAP UID is string type
                    from_email=from_address,
                    subject=msg.subject,
                    date=msg.date,
                    body=msg.text or msg.html,
                    message_id=message_id,
                    pdf_paths=pdf_paths,
                ))

    return emails_with_attachments


def reply_to_email(target_email: ReplyRequest, reply_body: str, label: str | None = None, mark_as_read: bool = True):
    """Sends a threaded reply to an email request object.
    
    Args:
        target_email: A ReplyRequest object containing from_address, subject, message_id, and uid
        reply_body: The text content of your reply message
        label: Gmail folder to search in for marking as read (optional)
        mark_as_read: Whether to mark the original email as seen after replying
    
    Example:
        >>> emails = read_emails("INBOX", limit=5, unread_only=True)
        >>> for email in emails:
        ...     reply_request = ReplyRequest(
        ...         from_address=email.from_email,
        ...         subject=email.subject,
        ...         message_id=email.message_id,
        ...         uid=email.uid
        ...     )
        ...     reply_to_email(reply_request, "Thanks for your message!")
    """
    

    from_address = target_email.from_address
    subject = target_email.subject
    message_id = target_email.message_id
    uid = target_email.uid
    
    reply = EmailMessage()
    reply["From"] = EMAIL_USER
    reply["To"] = from_address

    # Add Re: prefix if not already in thread
    reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"

    # Attach threading headers so Gmail groups it in the same conversation
    if message_id:
        reply["In-Reply-To"] = message_id
        reply["References"] = message_id

    reply.set_content(reply_body)

    # Send via Gmail SMTP - use smtp.gmail.com for SSL connection
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(EMAIL_USER, APP_PASSWORD)
        smtp.send_message(reply)

    # Optionally mark the original email as Read in Gmail
    if mark_as_read and label and uid is not None:
        with MailBox("imap.gmail.com").login(EMAIL_USER, APP_PASSWORD, initial_folder=label) as mailbox:
            mailbox.flag(str(uid), r"\Seen", True)


def send_email(to_address: str, subject: str, body: str, from_address: Optional[str] = None) -> tuple[bool, str]:
    """Send a simple email via Gmail SMTP.
    
    Args:
        to_address: Recipient email address
        subject: Email subject line
        body: Plain text email body
        from_address: Sender email address (defaults to EMAIL_USER if not provided)
        
    Returns:
        Tuple of (success, message)
    """
    try:
        reply = EmailMessage()
        reply["From"] = from_address or EMAIL_USER
        reply["To"] = to_address
        reply["Subject"] = subject
        
        reply.set_content(body)
        
        # Send via Gmail SMTP - use smtp.gmail.com for SSL connection
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(EMAIL_USER, APP_PASSWORD)
            smtp.send_message(reply)
        
        return True, "Email sent successfully"
    
    except Exception as e:
        return False, f"Failed to send email: {str(e)}"

