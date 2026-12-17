import email
import email.utils
from email.header import decode_header
import hashlib
import io
from pathlib import Path
from typing import Dict, Any, List
import pandas as pd
import pdfplumber
import trafilatura


def compute_thread_id(client_email: str, subject: str, content: str) -> str:
    raw = f"{client_email.strip().lower()}|{subject.strip().lower()}|{content.strip()[:500]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def extract_pdf_text(source: Path | bytes, filename: str = "uploaded.pdf") -> Dict[str, Any]:
    if isinstance(source, Path):
        raw_bytes = source.read_bytes()
        filename = source.name
    else:
        raw_bytes = source

    pages_text: List[str] = []
    with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages_text.append(f"[Page {idx}]\n{text.strip()}")

    return {
        "filename": filename,
        "file_hash": hashlib.sha256(raw_bytes).hexdigest(),
        "page_count": len(pages_text),
        "text": "\n\n".join(pages_text),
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


def parse_eml_bytes(raw_bytes: bytes, filename: str = "uploaded.eml") -> Dict[str, Any]:
    msg = email.message_from_bytes(raw_bytes)
    body_parts, pdfs = [], []

    if msg.is_multipart():
        for part in msg.walk():
            fname = part.get_filename()
            if fname and fname.lower().endswith(".pdf"):
                payload = part.get_payload(decode=True)
                if payload:
                    pdfs.append({"filename": fname, "bytes": payload})
            elif part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition") or ""):
                payload = part.get_payload(decode=True)
                if payload:
                    body_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="ignore"))
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            body_parts.append(payload.decode(msg.get_content_charset() or "utf-8", errors="ignore"))

    raw_from = msg.get("From", "unknown")
    decoded_from = "".join(
        p.decode(enc or "utf-8", errors="ignore") if isinstance(p, bytes) else p
        for p, enc in decode_header(raw_from)
    )
    return {
        "source": filename,
        "client_name": decoded_from.split("<")[0].strip() or "unknown",
        "client_email": email.utils.parseaddr(raw_from)[1] or "unknown",
        "subject": msg.get("Subject", filename),
        "issue_date": "",
        "validity_days": 30,
        "quoted_total": 0,
        "email_body": "\n".join(body_parts).strip(),
        "attachments": pdfs,
    }


def load_catalog_spreadsheet(source: Path | Any, filename: str = "") -> List[Dict[str, Any]]:
    name = filename.lower() if filename else str(source).lower()
    df = pd.read_excel(source) if name.endswith((".xlsx", ".xls")) else pd.read_csv(source)
    return df.fillna("").to_dict(orient="records")


def scrape_product_url(url: str) -> str:
    downloaded = trafilatura.fetch_url(url)
    return (trafilatura.extract(downloaded) or "") if downloaded else ""