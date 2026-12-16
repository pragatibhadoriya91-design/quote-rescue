from datetime import date, datetime
from typing import Optional, List
import json
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from my_project.db.models import Base, init_db, Product, Quote, ReviewLog

# Ensure database directory exists before creating engine
Path("my_project/database").mkdir(parents=True, exist_ok=True)

engine = create_engine("sqlite:///my_project/database/quote_rescue.db", echo=False)
init_db(engine)

session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Session:
    """Get a database session."""
    return session_local()


def close_session(session: Session):
    """Close and rollback a database session."""
    session.close()


# ==================== Products Functions ====================

def upsert_product(
    session: Session,
    item_code: str,
    name: str,
    base_cost_minor: Optional[int] = None,
    selling_price_minor: int = 0,
    currency: str = "INR",
    default_validity_days: int = 30
) -> Product:
    """Insert new equipment/service items or update existing rows by item_code."""
    product = session.query(Product).filter_by(item_code=item_code).first()
    
    if product:
        # Update existing product - capture old values BEFORE updating
        old_selling_price_minor = product.selling_price_minor
        old_base_cost_minor = product.base_cost_minor
        
        product.name = name
        product.base_cost_minor = base_cost_minor
        product.selling_price_minor = selling_price_minor
        product.currency = currency
        product.default_validity_days = default_validity_days
        product.is_active = True
        
        # Log price changes if they occurred
        if old_selling_price_minor != selling_price_minor:
            log_review_action(
                session, "product", item_code, "price_updated",
                str(old_selling_price_minor), str(selling_price_minor)
            )
    else:
        # Insert new product
        product = Product(
            item_code=item_code,
            name=name,
            base_cost_minor=base_cost_minor,
            selling_price_minor=selling_price_minor,
            currency=currency,
            default_validity_days=default_validity_days,
            is_active=True
        )
        session.add(product)
    
    session.flush()
    return product


def get_active_products(session: Session) -> List[Product]:
    """Fetch all active catalog items ordered by item_code."""
    return session.query(Product).filter_by(is_active=True).order_by(Product.item_code).all()


def get_product_by_code(session: Session, item_code: str) -> Optional[Product]:
    """Look up a single product row without filtering is_active status."""
    return session.query(Product).filter_by(item_code=item_code).first()


def archive_product(session: Session, item_code: str) -> bool:
    """Retire discontinued equipment safely with soft delete and audit log."""
    product = get_product_by_code(session, item_code)
    
    if not product:
        return False
    
    old_is_active = product.is_active
    product.is_active = False
    product.updated_at = datetime.utcnow()
    
    if old_is_active:  # Only log if it was actually active before archiving
        log_review_action(session, "product", item_code, "product_archived")
    
    session.flush()
    return True


# ==================== Quotes Functions ====================

def upsert_quote_from_extraction(
    session: Session,
    quote_data: dict
) -> Quote:
    """Save or update a quote from ExtractorAgent using thread_id as unique key."""
    existing = session.query(Quote).filter_by(thread_id=quote_data["thread_id"]).first()
    
    if not existing:
        # Insert new quote - verify item_code exists in products (set to None if not found)
        item_code = quote_data.get("item_code")
        valid_item_code = item_code if session.query(Product).filter_by(item_code=item_code).first() else None
        
        existing = Quote(
            thread_id=quote_data["thread_id"],
            client_name=quote_data.get("client_name"),
            client_email=quote_data.get("client_email"),
            item_code=valid_item_code,  # Set to None if product doesn't exist (prevents FK errors)
            gmail_uid=quote_data.get("gmail_uid"),
            message_id=quote_data.get("message_id"),
            subject=quote_data.get("subject"),
            locked_price_minor=quote_data.get("locked_price_minor", 0),
            currency=quote_data.get("currency", "INR"),
            issue_date=date.fromisoformat(quote_data["issue_date"]) if quote_data.get("issue_date") else None,
            expiry_date=date.fromisoformat(quote_data["expiry_date"]) if quote_data.get("expiry_date") else None,
            status_bucket=quote_data.get("status_bucket", "Needs Nudge"),
            extracted_evidence=json.dumps(quote_data.get("extracted_evidence", {})),
            matched_policies=json.dumps(quote_data.get("matched_policies", [])) if quote_data.get("matched_policies") else None,
            draft_followup=quote_data.get("draft_followup", ""),
            policy_warning=quote_data.get("policy_warning"),
            review_state="pending"
        )
    else:
        # Update existing quote (preserve locked_price_minor)
        existing.status_bucket = quote_data.get("status_bucket", existing.status_bucket)
        existing.expiry_date = date.fromisoformat(quote_data["expiry_date"]) if quote_data.get("expiry_date") else None
        existing.extracted_evidence = json.dumps(quote_data.get("extracted_evidence", {}))
        existing.matched_policies = json.dumps(quote_data.get("matched_policies", [])) if quote_data.get("matched_policies") else None
        existing.draft_followup = quote_data.get("draft_followup", "")
        existing.policy_warning = quote_data.get("policy_warning")
    
    session.add(existing)  # Ensure new quotes are added to session
    session.flush()
    return existing


def list_quotes_for_review(
    session: Session,
    today_date: date,
    status_filter: Optional[str] = None
) -> List[Quote]:
    """Load pending or snoozed quotes for Human Gate #2."""
    query = session.query(Quote).filter(
        (Quote.review_state == "pending") |
        ((Quote.review_state == "snoozed") & (Quote.snooze_until <= today_date))
    )
    
    if status_filter:
        query = query.filter_by(status_bucket=status_filter)
    
    return query.order_by(Quote.issue_date.desc()).all()


def update_quote_draft(session: Session, thread_id: str, new_draft_text: str) -> Quote:
    """Save founder edits to draft_followup and record in review_logs."""
    quote = session.query(Quote).filter_by(thread_id=thread_id).first()
    
    if not quote:
        raise ValueError(f"Quote with thread_id {thread_id} not found")
    
    old_draft = quote.draft_followup
    quote.draft_followup = new_draft_text
    quote.review_state = "edited"
    
    log_review_action(
        session, "quote", thread_id, "edited",
        old_value=old_draft[:500] if old_draft else None,  # Truncate for storage
        new_value=new_draft_text[:500]
    )
    
    session.flush()
    return quote


def set_quote_review_decision(
    session: Session,
    thread_id: str,
    decision: str,
    snooze_until: Optional[date] = None,
    risk_acknowledged: bool = False
) -> Quote:
    """Apply founder's final checkpoint decision with validation."""
    valid_decisions = {"approved", "snoozed", "deleted"}
    
    if decision not in valid_decisions:
        raise ValueError(f"Invalid decision. Must be one of {valid_decisions}")
    
    quote = session.query(Quote).filter_by(thread_id=thread_id).first()
    
    if not quote:
        raise ValueError(f"Quote with thread_id {thread_id} not found")
    
    # Validate risk acknowledgment for approved quotes with warnings
    if decision == "approved" and quote.policy_warning and not risk_acknowledged:
        raise ValueError("risk_acknowledged must be True when policy_warning is set and decision is 'approved'")
    
    old_review_state = quote.review_state
    old_snooze_until = quote.snooze_until
    
    if decision == "deleted":
        quote.review_state = "deleted"
    elif decision == "snoozed":
        quote.review_state = "snoozed"
        quote.snooze_until = snooze_until
    else:  # approved
        quote.review_state = "approved"
    
    log_review_action(
        session, "quote", thread_id, decision,
        old_value=old_review_state,
        new_value=decision
    )
    
    session.flush()
    return quote


# ==================== Review Logs Functions ====================

def log_review_action(
    session: Session,
    entity_type: str,
    entity_id: str,
    action: str,
    old_value: Optional[str] = None,
    new_value: Optional[str] = None
) -> ReviewLog:
    """Create a ReviewLog record with UTC timestamp."""
    log_entry = ReviewLog(
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        old_value=old_value,
        new_value=new_value,
        timestamp=datetime.utcnow()
    )
    
    session.add(log_entry)
    session.flush()
    return log_entry


def get_recent_logs(session: Session, limit: int = 50) -> List[ReviewLog]:
    """Return latest ReviewLog records ordered by timestamp descending."""
    return session.query(ReviewLog).order_by(ReviewLog.timestamp.desc()).limit(limit).all()

