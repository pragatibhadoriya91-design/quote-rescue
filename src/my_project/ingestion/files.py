"""Offline file parsers (.pdf, .csv, .xlsx, .eml) and SSRF-safe URL scraping."""

import email
import email.utils
from email.header import decode_header
import hashlib
import html
import io
import ipaddress
from pathlib import Path
import re
import socket
from typing import Dict, Any, List
from urllib.parse import urlparse

import pandas as pd
import pdfplumber
import trafilatura

try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None


def compute_thread_id(client_email: str, subject: str, content: str) -> str:
    raw = f"{(client_email or '').strip().lower()}|{(subject or '').strip().lower()}|{(content or '').strip()[:500]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _safe_int(val: Any, default: int = 30) -> int:
    if val is None:
        return default
    raw = str(val).strip()
    if not raw or raw.lower() in {"unknown", "none", "nan", "null"}:
        return default
    m = re.search(r"-?\d+", raw)
    return int(m.group(0)) if m else default


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    raw = str(val).strip()
    if not raw or raw.lower() in {"unknown", "none", "nan", "null"}:
        return default
    cleaned = re.sub(r"(?i)(?:rs\.?|inr|usd|eur|gbp|₹|\$|€|£|/-)", "", raw)
    cleaned = re.sub(r"[^0-9.\-]", "", cleaned.replace(",", ""))
    if not cleaned or cleaned in {"-", ".", "-."}:
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw_html or "")
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p\s*>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())


def _decode_mime_header(raw_header: str) -> str:
    if not raw_header:
        return ""
    parts = []
    for chunk, enc in decode_header(raw_header):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="ignore"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def extract_pdf_text(source: Path | bytes, filename: str = "uploaded.pdf") -> Dict[str, Any]:
    if isinstance(source, Path):
        raw_bytes = source.read_bytes()
        filename = source.name
    else:
        raw_bytes = source or b""

    if not raw_bytes:
        return {"filename": Path(filename).name, "file_hash": "", "page_count": 0, "text": ""}

    pages_text: List[str] = []
    try:
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                if text.strip():
                    pages_text.append(f"[Page {idx}]\n{text.strip()}")
    except Exception as exc:
        if PdfReader is None:
            raise ValueError(f"Could not read PDF '{filename}': {exc}") from exc

    if not pages_text and PdfReader is not None:
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            for idx, page in enumerate(reader.pages, start=1):
                text = page.extract_text() or ""
                if text.strip():
                    pages_text.append(f"[Page {idx}]\n{text.strip()}")
        except Exception as exc:
            raise ValueError(f"Could not read PDF '{filename}': {exc}") from exc

    return {
        "filename": Path(filename).name,
        "file_hash": hashlib.sha256(raw_bytes).hexdigest(),
        "page_count": len(pages_text),
        "text": "\n\n".join(pages_text),
    }


def is_emails_csv(csv_bytes: bytes, filename: str = "") -> bool:
    """Detect whether a CSV contains quote email threads vs product catalog rows."""
    try:
        preview = pd.read_csv(io.BytesIO(csv_bytes), nrows=0)
        cols = {str(c).strip().lower() for c in preview.columns}
        email_markers = {"email_body", "subject", "client_email", "body", "message"}
        catalog_markers = {"item_code", "sku", "selling_price", "base_cost", "unit_price"}
        if cols & email_markers:
            return True
        if cols & catalog_markers:
            return False
    except Exception:
        pass
    return "email" in (filename or "").lower()


def load_emails_csv(csv_source: Path | Any) -> List[Dict[str, Any]]:
    df = pd.read_csv(csv_source).fillna("")
    df.columns = [str(c).strip().lower() for c in df.columns]

    def _pick(row, keys, default=""):
        for k in keys:
            if k in row and str(row[k]).strip() != "":
                return row[k]
        return default

    records = []
    for _, row in df.iterrows():
        records.append({
            "source": "csv_import",
            "case_id": str(_pick(row, ["case_id", "id"], "")),
            "client_name": str(_pick(row, ["client_name", "client", "sender_name", "name"], "unknown")),
            "client_email": str(_pick(row, ["client_email", "from_email", "from", "sender", "email"], "unknown")),
            "subject": str(_pick(row, ["subject", "title"], "(No Subject)")),
            "issue_date": str(_pick(row, ["issue_date", "date", "sent_date"], "")),
            "validity_days": _safe_int(_pick(row, ["validity_days", "validity"], 30), default=30),
            "quoted_total": _safe_float(_pick(row, ["quoted_total", "total", "amount", "price"], 0.0), default=0.0),
            "attachment_file": str(_pick(row, ["attachment_file", "attachment"], "")),
            "email_body": str(_pick(row, ["email_body", "body", "message", "content"], "")),
            "attachments": [],
        })
    return records


def parse_eml_bytes(raw_bytes: bytes, filename: str = "uploaded.eml") -> Dict[str, Any]:
    msg = email.message_from_bytes(raw_bytes)
    body_parts: List[str] = []
    html_parts: List[str] = []
    pdfs: List[Dict[str, Any]] = []

    if msg.is_multipart():
        for part in msg.walk():
            fname = _decode_mime_header(part.get_filename() or "")
            disp = str(part.get("Content-Disposition") or "").lower()
            ctype = part.get_content_type().lower()

            if fname and fname.lower().endswith(".pdf"):
                payload = part.get_payload(decode=True)
                if payload:
                    pdfs.append({"filename": Path(fname).name, "bytes": payload})
            elif ctype == "text/plain" and "attachment" not in disp:
                payload = part.get_payload(decode=True)
                if payload:
                    body_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="ignore"))
            elif ctype == "text/html" and "attachment" not in disp:
                payload = part.get_payload(decode=True)
                if payload:
                    html_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="ignore"))
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            decoded = payload.decode(msg.get_content_charset() or "utf-8", errors="ignore")
            if msg.get_content_type().lower() == "text/html":
                html_parts.append(decoded)
            else:
                body_parts.append(decoded)

    body_text = "\n".join(body_parts).strip()
    if not body_text and html_parts:
        body_text = _strip_html("\n".join(html_parts))

    raw_from = _decode_mime_header(msg.get("From", "unknown"))
    parsed_name, parsed_addr = email.utils.parseaddr(raw_from)
    subject = _decode_mime_header(msg.get("Subject", filename)) or Path(filename).name

    issue_date_str = ""
    raw_date = msg.get("Date")
    if raw_date:
        try:
            issue_date_str = email.utils.parsedate_to_datetime(raw_date).date().isoformat()
        except Exception:
            issue_date_str = ""

    raw_msg_id = (msg.get("Message-ID") or "").strip() or None

    return {
        "source": Path(filename).name,
        "client_name": parsed_name.strip('"\' ') or raw_from.split("<")[0].strip('"\' ') or "unknown",
        "client_email": parsed_addr or "unknown",
        "subject": subject,
        "issue_date": issue_date_str,
        "validity_days": 30,
        "quoted_total": 0,
        "email_body": body_text,
        "message_id": raw_msg_id,
        "attachments": pdfs,
    }


def _normalize_catalog_col(col_name: str) -> str:
    c = re.sub(r"[^a-z0-9]+", "_", str(col_name).strip().lower()).strip("_")
    if c in {"item_code", "sku", "code", "product_code", "part_no", "item_id"}:
        return "item_code"
    if c in {"name", "item_name", "product", "product_name", "equipment", "description", "title"}:
        return "name"
    if any(k in c for k in ("base_cost", "unit_cost", "cost_price", "purchase_price", "cost")):
        return "base_cost"
    if any(k in c for k in ("selling_price", "sell_price", "unit_price", "mrp", "rate", "price")):
        return "selling_price"
    if "curr" in c:
        return "currency"
    if "validity" in c:
        return "default_validity_days"
    return c


def load_catalog_spreadsheet(source: Path | Any, filename: str = "") -> List[Dict[str, Any]]:
    name = filename.lower() if filename else str(source).lower()
    df = pd.read_excel(source) if name.endswith((".xlsx", ".xls")) else pd.read_csv(source)
    df = df.dropna(how="all").fillna("")
    df.columns = [_normalize_catalog_col(c) for c in df.columns]

    rows: List[Dict[str, Any]] = []
    for rec in df.to_dict(orient="records"):
        code = str(rec.get("item_code", "")).strip()
        prod_name = str(rec.get("name", "")).strip()
        if not code and not prod_name:
            continue
        rows.append({
            "item_code": code,
            "name": prod_name,
            "base_cost": _safe_float(rec.get("base_cost", 0.0), default=0.0),
            "selling_price": _safe_float(rec.get("selling_price", 0.0), default=0.0),
            "currency": (str(rec.get("currency", "INR")).strip().upper() or "INR"),
            "default_validity_days": _safe_int(rec.get("default_validity_days", 30), default=30),
        })
    return rows


def _is_safe_public_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local"):
        return False
    try:
        ip_str = socket.gethostbyname(host)
        ip = ipaddress.ip_address(ip_str)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast)
    except Exception:
        return False


def scrape_product_url(url: str) -> str:
    clean_url = url.strip()
    if not _is_safe_public_url(clean_url):
        raise ValueError("Please provide a valid public http(s) URL (local/private addresses are blocked).")
    downloaded = trafilatura.fetch_url(clean_url)
    return (trafilatura.extract(downloaded) or "") if downloaded else ""