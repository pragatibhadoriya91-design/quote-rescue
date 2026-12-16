"""Database models for Quote Rescue pricing, quotes, and full founder activity history."""

from datetime import date, datetime, timezone
from typing import Optional, List
import json

from sqlalchemy import Integer, String, Text, Boolean, DateTime, ForeignKey, Date, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship, declarative_base

Base = declarative_base()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Product(Base):
    """Master equipment/service price book (integer minor units)."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    base_cost_minor: Mapped[int] = mapped_column(Integer, default=0)
    selling_price_minor: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(10), default="INR")
    default_validity_days: Mapped[int] = mapped_column(Integer, default=30)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=utc_now, onupdate=utc_now)

    quotes: Mapped[List["Quote"]] = relationship("Quote", back_populates="product")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "item_code": self.item_code,
            "name": self.name,
            "base_cost_minor": self.base_cost_minor or 0,
            "selling_price_minor": self.selling_price_minor or 0,
            "currency": self.currency or "INR",
            "default_validity_days": self.default_validity_days or 30,
            "is_active": bool(self.is_active),
            "archived_at": self.archived_at.isoformat() if self.archived_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class PricePolicy(Base):
    """Hard numeric policy thresholds (e.g., Day-25 expiry warning)."""

    __tablename__ = "price_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_key: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    policy_name: Mapped[str] = mapped_column(String(200), nullable=False)
    numeric_value: Mapped[float] = mapped_column(Float, nullable=False)
    rule_description: Mapped[str] = mapped_column(Text, nullable=False)
    requires_founder_ack: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class IntakeSession(Base):
    """ChatGPT-style chronological session entries for the collapsible left sidebar."""

    __tablename__ = "intake_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    total_candidates: Mapped[int] = mapped_column(Integer, default=0)
    approved_for_ai: Mapped[int] = mapped_column(Integer, default=0)
    excluded_at_gate1: Mapped[int] = mapped_column(Integer, default=0)
    snapshot_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    quotes: Mapped[List["Quote"]] = relationship("Quote", back_populates="session_batch")


class Quote(Base):
    """Tracked proposals with locked price snapshots."""

    __tablename__ = "quotes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    session_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("intake_sessions.id"), nullable=True)
    client_name: Mapped[Optional[str]] = mapped_column(String(200))
    client_email: Mapped[Optional[str]] = mapped_column(String(255))
    item_code: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey("products.item_code"), nullable=True)
    items_json: Mapped[str] = mapped_column(Text, default="[]")
    locked_price_minor: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(10), default="INR")
    issue_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status_bucket: Mapped[str] = mapped_column(String(50), default="Needs Nudge")
    buyer_objection: Mapped[str] = mapped_column(Text, default="unknown")
    extracted_evidence: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    matched_policies: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    draft_followup: Mapped[str] = mapped_column(Text, default="")
    draft_history_json: Mapped[str] = mapped_column(Text, default="[]")
    policy_warning: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    review_state: Mapped[str] = mapped_column(String(20), default="pending")
    snooze_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    email_message_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    email_uid: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    product: Mapped[Optional["Product"]] = relationship("Product", back_populates="quotes")
    session_batch: Mapped[Optional["IntakeSession"]] = relationship("IntakeSession", back_populates="quotes")
    review_logs: Mapped[List["ReviewLog"]] = relationship("ReviewLog", foreign_keys="ReviewLog.quote_id", cascade="all, delete-orphan")


class ReviewLog(Base):
    """Immutable compliance & founder activity audit trail."""

    __tablename__ = "review_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(50), default="Founder", nullable=False)
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    old_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    quote_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("quotes.id"), nullable=True)
    product_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("products.id"), nullable=True)

    quote: Mapped[Optional["Quote"]] = relationship("Quote", foreign_keys=[quote_id], back_populates="review_logs")
    product: Mapped[Optional["Product"]] = relationship("Product", foreign_keys=[product_id])


def init_db(db_connection) -> None:
    Base.metadata.create_all(bind=db_connection)