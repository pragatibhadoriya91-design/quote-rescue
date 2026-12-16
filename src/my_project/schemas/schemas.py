from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional


# ==================== Gmail Email Schemas ====================

class GmailEmail(BaseModel):
    """Base Gmail email schema."""
    uid: Optional[str] = None  # IMAP UID is returned as string by imap_tools, may be None
    from_email: str
    subject: str
    date: datetime
    body: str
    message_id: Optional[str] = None  # May not exist for all emails
    attachments: list[dict] = Field(default_factory=list)  # [{"filename": str, "path": str, "text": str}]


class GmailEmailWithAttachments(BaseModel):
    """Extended GmailEmail with PDF attachment paths."""
    uid: Optional[str] = None  # IMAP UID is returned as string by imap_tools, may be None
    from_email: str
    subject: str
    date: datetime
    body: str
    message_id: Optional[str] = None  # May not exist for all emails
    pdf_paths: list[str] = Field(default_factory=list, description="Paths to extracted PDF attachments")


# ==================== Email Reply Request Schema ====================

class ReplyRequest(BaseModel):
    from_address: str = Field(..., description="Sender email address")
    subject: str = Field(..., description="Email subject line")
    message_id: Optional[str] = Field(None, description="Message ID for threading")
    uid: Optional[str] = Field(None, description="IMAP UID (string) for marking as read")


# ==================== New Pydantic Schemas ====================

class ProductRow(BaseModel):
    """Schema for product data from Excel price book."""
    item_code: str = Field(..., description="Unique product code")
    name: str = Field(..., description="Product name")
    base_cost_minor: Optional[int] = Field(None, description="Base cost in minor units (paise/cents)")
    selling_price_minor: int = Field(..., ge=0, description="Selling price in minor units (paise/cents)")
    currency: str = Field(default="INR", pattern="^(INR|USD|EUR)$", description="Currency code")
    default_validity_days: int = Field(default=30, ge=1, description="Default quote validity period in days")


class ExtractedQuote(BaseModel):
    """Structured data extracted from email/PDF by ExtractorAgent."""
    thread_id: str = Field(..., description="Gmail thread ID for deduplication")
    client_name: Optional[str] = Field(None, description="Client name from email signature or body")
    client_email: Optional[str] = Field(None, description="Client email address")
    item_code: Optional[str] = Field(None, description="Requested product code")
    locked_price_minor: int = Field(default=0, ge=0, description="Locked price snapshot in minor units")
    currency: str = Field(default="INR", pattern="^(INR|USD|EUR)$", description="Currency code")
    issue_date: Optional[str] = Field(None, description="Issue date as ISO format string (YYYY-MM-DD)")
    expiry_date: Optional[str] = Field(None, description="Expiry date as ISO format string (YYYY-MM-DD)")
    status_bucket: str = Field(default="Needs Nudge", description="Status bucket classification")
    extracted_evidence: dict = Field(default_factory=dict, description="Email excerpts, PDF filename, version tag, objections")
    matched_policies: list = Field(default_factory=list, description="RAG policy excerpts that match")
    draft_followup: str = Field(default="", description="AI-drafted follow-up message")
    policy_warning: Optional[str] = Field(None, description="Policy violation warning (e.g., EXPIRED_QUOTE)")


class GuardrailCheck(BaseModel):
    """Guardrail validation results for output safety."""
    price_matches_locked: bool = Field(..., description="Whether quoted price matches locked_price_minor")
    discount_authorized: bool = Field(..., description="Whether any discount is authorized by policy")
    unknown_fields_resolved: bool = Field(..., description="Whether all unknown questions have [FOUNDER: confirm ...] placeholders")
    prompt_injection_blocked: bool = Field(..., description="Whether prompt injection attempts were blocked")


# GmailEmail is an alias for backward compatibility with GmailEmailWithAttachments
# Use GmailEmailWithAttachments directly when you need the full type
