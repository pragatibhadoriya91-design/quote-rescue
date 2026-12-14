import hashlib
import io
from pathlib import Path
from typing import Dict, Any, List
import pandas as pd
import pdfplumber
import trafilatura
from sqlalchemy.orm import Session

from my_project.models import Quote


def compute_fingerprint(client_email: str, subject: str, content: str) -> str:
    """Create a deterministic SHA-256 hash so re-importing never creates duplicates."""
    raw = f"{client_email.strip().lower()}|{subject.strip().lower()}|{content.strip()[:500]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_bytes_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def quote_exists(session: Session, fingerprint: str) -> bool:
    return session.query(Quote).filter_by(quote_fingerprint=fingerprint).first() is not None


def extract_pdf_text(source: Path | bytes) -> Dict[str, Any]:
    """Extract clean text and page count from a PDF file path or raw bytes."""
    if isinstance(source, Path):
        raw_bytes = source.read_bytes()
        filename = source.name
    else:
        raw_bytes = source
        filename = "uploaded.pdf"

    pages_text: List[str] = []
    with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                pages_text.append(f"[Page {idx}]\n{text.strip()}")

    return {
        "filename": filename,
        "file_hash": compute_bytes_hash(raw_bytes),
        "page_count": len(pages_text),
        "text": "\n\n".join(pages_text),
    }


def load_catalog_spreadsheet(source: Path | Any, filename: str = "") -> pd.DataFrame:
    """Parse .csv or .xlsx equipment catalogs directly with pandas (zero AI)."""
    name = filename.lower() if filename else str(source).lower()
    if name.endswith(".xlsx") or name.endswith(".xls"):
        df = pd.read_excel(source)
    else:
        df = pd.read_csv(source)
    return df.fillna("")


def scrape_product_url(url: str) -> str:
    """Fetch and strip HTML clutter from a product web page."""
    downloaded = trafilatura.fetch_url(url)
    if not downloaded:
        return ""
    return trafilatura.extract(downloaded) or ""