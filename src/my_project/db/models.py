"""Database models for Quote Rescue pricing and quote management system."""

from datetime import date, datetime
from typing import Optional, List
import json

from sqlalchemy import Integer, String, Text, Boolean, DateTime, ForeignKey, Date, Numeric
from sqlalchemy.orm import Mapped, mapped_column, relationship, declarative_base

Base = declarative_base()


class Product(Base):
    """Product catalog from Excel price book."""
    
    __tablename__ = 'products'
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    base_cost_minor: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # Base cost in minor units (paise/cents)
    selling_price_minor: Mapped[int] = mapped_column(Integer, default=0)  # Stored in paise/cents
    currency: Mapped[str] = mapped_column(String(10), default='INR')
    default_validity_days: Mapped[int] = mapped_column(Integer, default=30)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    quotes: Mapped[List["Quote"]] = relationship("Quote", back_populates="product", cascade="all, delete-orphan")
    review_logs: Mapped[List["ReviewLog"]] = relationship("ReviewLog", foreign_keys="ReviewLog.product_id", back_populates="product")
    
    def to_dict(self):
        return {
            'id': self.id,
            'item_code': self.item_code,
            'name': self.name,
            'base_cost_minor': self.base_cost_minor,
            'selling_price_minor': self.selling_price_minor if self.selling_price_minor is not None else 0,
            'currency': self.currency if self.currency else 'INR',
            'default_validity_days': self.default_validity_days if self.default_validity_days is not None else 30,
            'is_active': self.is_active if self.is_active is not None else True,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class Quote(Base):
    """Tracked proposals with locked price snapshots."""
    
    __tablename__ = 'quotes'
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    client_name: Mapped[Optional[str]] = mapped_column(String(200))
    client_email: Mapped[Optional[str]] = mapped_column(String(255))
    item_code: Mapped[Optional[str]] = mapped_column(String(50), ForeignKey('products.item_code'), nullable=True)
    gmail_uid: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # IMAP UID as string
    message_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)  # Gmail Message-ID
    subject: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)  # Email subject line
    locked_price_minor: Mapped[int] = mapped_column(Integer, default=0)  # Snapshot at issue time (paise/cents)
    currency: Mapped[str] = mapped_column(String(10), default='INR')
    issue_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status_bucket: Mapped[str] = mapped_column(String(50), default="Needs Nudge")  # "Needs Nudge", "Expiring Soon", etc.
    extracted_evidence: Mapped[str] = mapped_column(Text, nullable=False)  # JSON string: email excerpts, PDF filename, version tag, objections
    matched_policies: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON string: RAG policy excerpts
    draft_followup: Mapped[str] = mapped_column(Text, default="")  # Editable follow-up message from DraftingAgent
    policy_warning: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # e.g., "EXPIRED_QUOTE", "UNAUTHORIZED_DISCOUNT_ASK"
    review_state: Mapped[str] = mapped_column(String(20), default="pending")  # "pending", "approved", "edited", "snoozed", "deleted"
    snooze_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    
    # Relationships
    product: Mapped["Product"] = relationship("Product", back_populates="quotes")
    review_logs: Mapped[List["ReviewLog"]] = relationship("ReviewLog", foreign_keys="ReviewLog.quote_id", back_populates="quote", cascade="all, delete-orphan")
    
    def to_dict(self):
        return {
            'id': self.id,
            'thread_id': self.thread_id,
            'client_name': self.client_name,
            'client_email': self.client_email,
            'item_code': self.item_code,
            'gmail_uid': self.gmail_uid,
            'message_id': self.message_id,
            'subject': self.subject,
            'locked_price_minor': self.locked_price_minor,
            'currency': self.currency,
            'issue_date': self.issue_date.isoformat() if self.issue_date else None,
            'expiry_date': self.expiry_date.isoformat() if self.expiry_date else None,
            'status_bucket': self.status_bucket,
            'extracted_evidence': json.loads(self.extracted_evidence) if self.extracted_evidence else {},
            'matched_policies': json.loads(self.matched_policies) if self.matched_policies else [],
            'draft_followup': self.draft_followup,
            'policy_warning': self.policy_warning,
            'review_state': self.review_state,
            'snooze_until': self.snooze_until.isoformat() if self.snooze_until else None
        }


class ReviewLog(Base):
    """Immutable audit trail for compliance."""
    
    __tablename__ = 'review_logs'
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(20), nullable=False)  # "quote" or "product_price"
    entity_id: Mapped[str] = mapped_column(String(100), nullable=False)  # thread_id or item_code
    action: Mapped[str] = mapped_column(String(30), nullable=False)  # "approved", "edited", "snoozed", "deleted", "price_updated", "product_archived"
    old_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationships
    quote_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey('quotes.id'), nullable=True)
    product_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey('products.id'), nullable=True)

    quote: Mapped["Quote"] = relationship("Quote", foreign_keys=[quote_id], back_populates="review_logs")
    product: Mapped["Product"] = relationship("Product", foreign_keys=[product_id], back_populates="review_logs")
    
    def to_dict(self):
        return {
            'id': self.id,
            'entity_type': self.entity_type,
            'entity_id': self.entity_id,
            'action': self.action,
            'old_value': self.old_value,
            'new_value': self.new_value,
            'timestamp': self.timestamp.isoformat() if self.timestamp else None
        }


def init_db(db_connection):
    """Initialize database tables."""
    Base.metadata.create_all(bind=db_connection)