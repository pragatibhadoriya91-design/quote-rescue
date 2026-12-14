from datetime import datetime, date, timezone
from typing import List, Optional
from pydantic import BaseModel, Field
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ==========================================
# 1. SQLALCHEMY TABLES (5 Normalized Tables)
# ==========================================

class EquipmentCatalog(Base):
    __tablename__ = "equipment_catalog"

    id = Column(Integer, primary_key=True, autoincrement=True)
    item_code = Column(String, unique=True, nullable=False, index=True)
    name = Column(String, nullable=False)
    base_cost_minor = Column(Integer, nullable=False)       # Stored in paise/cents
    selling_price_minor = Column(Integer, nullable=False)   # Stored in paise/cents
    currency = Column(String, default="INR", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    archived_at = Column(DateTime, nullable=True)


class PricePolicy(Base):
    __tablename__ = "price_policies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    policy_key = Column(String, unique=True, nullable=False, index=True)
    policy_name = Column(String, nullable=False)
    numeric_value = Column(Float, nullable=False)
    rule_description = Column(Text, nullable=False)
    requires_founder_ack = Column(Boolean, default=True, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)


class PriceAuditLog(Base):
    __tablename__ = "price_audit_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_type = Column(String, nullable=False)   # e.g., "equipment_catalog" or "price_policies"
    entity_id = Column(Integer, nullable=False)
    field_changed = Column(String, nullable=False)
    old_value = Column(String, nullable=False)
    new_value = Column(String, nullable=False)
    reason = Column(String, default="Manual update", nullable=False)
    changed_at = Column(DateTime, default=utc_now, nullable=False)


class Quote(Base):
    __tablename__ = "quotes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    quote_fingerprint = Column(String, unique=True, nullable=False, index=True)
    client_name = Column(String, nullable=False)
    client_email = Column(String, nullable=False)
    source_file_hash = Column(String, nullable=True)
    items_json = Column(Text, default="[]", nullable=False)
    locked_total_minor = Column(Integer, nullable=False)
    currency = Column(String, default="INR", nullable=False)
    issue_date = Column(Date, nullable=True)
    expiry_date = Column(Date, nullable=True)
    status_bucket = Column(String, default="Needs Nudge", nullable=False)
    buyer_objection = Column(Text, default="unknown", nullable=False)
    evidence_json = Column(Text, default="{}", nullable=False)
    draft_message = Column(Text, default="", nullable=False)
    review_state = Column(String, default="pending_review", nullable=False)  # pending_review | approved | edited | snoozed | dismissed

    reviews = relationship("ReviewAction", back_populates="quote", cascade="all, delete-orphan")


class ReviewAction(Base):
    __tablename__ = "review_actions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    quote_id = Column(Integer, ForeignKey("quotes.id"), nullable=False)
    action_type = Column(String, nullable=False)  # approved, edited, snoozed, dismissed
    risk_acknowledged = Column(Boolean, default=False, nullable=False)
    final_message = Column(Text, nullable=True)
    snooze_until = Column(Date, nullable=True)
    acted_at = Column(DateTime, default=utc_now, nullable=False)

    quote = relationship("Quote", back_populates="reviews")


# ==========================================
# 2. PYDANTIC SCHEMAS (AI Output Bouncers)
# ==========================================

class QuotedItemSchema(BaseModel):
    item_code: str = Field(default="unknown", description="Catalog code if present, else 'unknown'")
    name: str = Field(..., description="Name of the equipment or service")
    quantity: int = Field(default=1, ge=1)
    unit_price_minor: Optional[int] = Field(default=None, description="Unit price in minor units if stated")


class ExtractedQuoteSchema(BaseModel):
    client_name: str = Field(..., description="Client or company name, or 'unknown'")
    client_email: str = Field(default="unknown", description="Client email address, or 'unknown'")
    quoted_items: List[QuotedItemSchema] = Field(default_factory=list)
    total_amount_minor: int = Field(..., ge=0, description="Total quote amount in minor units (e.g. paise/cents)")
    currency: str = Field(default="INR")
    issue_date: str = Field(default="unknown", description="YYYY-MM-DD or 'unknown'")
    validity_days: Optional[int] = Field(default=None, description="Number of days quote is valid")
    buyer_objection: str = Field(default="unknown", description="Exact buyer objection or question, or 'unknown'")
    discount_requested_pct: Optional[float] = Field(default=None, description="Percentage discount asked by buyer, if any")
    exact_excerpt: str = Field(..., description="Verbatim quote/email snippet supporting these facts")