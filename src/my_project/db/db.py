from datetime import date, datetime
from pathlib import Path
from typing import Optional, List
import json

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from my_project.db.models import (
    Base,
    init_db,
    Product,
    PricePolicy,
    IntakeSession,
    Quote,
    ReviewLog,
    utc_now,
)

DB_DIR = Path("my_project/database")
DB_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DB_DIR / "quote_rescue.db"

engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})
init_db(engine)

session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Session:
    return session_local()


def to_minor_units(amount: float | int | str) -> int:
    clean_str = str(amount).replace(",", "").replace("₹", "").replace("$", "").replace("€", "").replace("Rs.", "").replace("Rs", "").strip()
    if not clean_str:
        return 0
    return int(round(float(clean_str) * 100))


def format_money(minor_units: int, currency: str = "INR") -> str:
    symbols = {"INR": "₹", "USD": "$", "EUR": "€"}
    symbol = symbols.get((currency or "INR").upper(), f"{currency} ")
    return f"{symbol}{(minor_units or 0) / 100.0:,.2f}"


# ==================== Products ====================

def upsert_product(
    session: Session,
    item_code: str,
    name: str,
    base_cost_minor: int = 0,
    selling_price_minor: int = 0,
    currency: str = "INR",
    default_validity_days: int = 30,
    reason: str = "Catalog update",
) -> Product:
    product = session.query(Product).filter_by(item_code=item_code).first()

    if product:
        old_cost = product.base_cost_minor
        old_price = product.selling_price_minor

        if old_cost != base_cost_minor:
            log_review_action(
                session, "product", item_code, "cost_updated",
                str(old_cost), str(base_cost_minor), reason=reason, product_id=product.id
            )
        if old_price != selling_price_minor:
            log_review_action(
                session, "product", item_code, "price_updated",
                str(old_price), str(selling_price_minor), reason=reason, product_id=product.id
            )

        product.name = name
        product.base_cost_minor = base_cost_minor
        product.selling_price_minor = selling_price_minor
        product.currency = currency
        product.default_validity_days = default_validity_days
        product.is_active = True
        product.archived_at = None
    else:
        product = Product(
            item_code=item_code,
            name=name,
            base_cost_minor=base_cost_minor,
            selling_price_minor=selling_price_minor,
            currency=currency,
            default_validity_days=default_validity_days,
            is_active=True,
        )
        session.add(product)
        session.flush()
        log_review_action(
            session, "product", item_code, "product_created",
            None, f"{name} ({format_money(selling_price_minor, currency)})",
            reason=reason, product_id=product.id
        )

    session.commit()
    session.refresh(product)
    return product


def get_active_products(session: Session) -> List[Product]:
    return session.query(Product).filter_by(is_active=True).order_by(Product.item_code).all()


def get_all_products(session: Session) -> List[Product]:
    return session.query(Product).order_by(Product.is_active.desc(), Product.item_code).all()


def archive_product(session: Session, item_code: str, reason: str = "Discontinued") -> bool:
    product = session.query(Product).filter_by(item_code=item_code).first()
    if not product:
        return False
    if product.is_active:
        product.is_active = False
        product.archived_at = utc_now()
        log_review_action(
            session, "product", item_code, "product_archived",
            "active", "archived", reason=reason, product_id=product.id
        )
        session.commit()
    return True


# ==================== History Sessions (ChatGPT-Style Sidebar) ====================

def create_intake_session(
    session: Session,
    title: str,
    source_type: str,
    total_candidates: int,
    approved_for_ai: int,
    excluded_at_gate1: int,
    snapshot: dict,
) -> IntakeSession:
    batch = IntakeSession(
        title=title,
        source_type=source_type,
        total_candidates=total_candidates,
        approved_for_ai=approved_for_ai,
        excluded_at_gate1=excluded_at_gate1,
        snapshot_json=json.dumps(snapshot, default=str),
    )
    session.add(batch)
    session.flush()
    log_review_action(
        session, "intake", str(batch.id), "intake_batch_processed",
        None, f"{title} ({approved_for_ai} analyzed, {excluded_at_gate1} excluded at Gate #1)",
        actor="Founder"
    )
    session.commit()
    session.refresh(batch)
    return batch


def list_intake_sessions(session: Session, limit: int = 30) -> List[IntakeSession]:
    return session.query(IntakeSession).order_by(IntakeSession.created_at.desc()).limit(limit).all()


# ==================== Quotes & Gate #2 ====================

def upsert_quote_from_extraction(session: Session, quote_data: dict) -> Quote:
    existing = session.query(Quote).filter_by(thread_id=quote_data["thread_id"]).first()
    initial_draft = quote_data.get("draft_followup", "")

    if not existing:
        history = [{"version": "v1 (AI Draft)", "text": initial_draft, "at": utc_now().isoformat()}] if initial_draft else []
        existing = Quote(
            thread_id=quote_data["thread_id"],
            session_id=quote_data.get("session_id"),
            client_name=quote_data.get("client_name"),
            client_email=quote_data.get("client_email"),
            item_code=quote_data.get("item_code"),
            items_json=json.dumps(quote_data.get("items", [])),
            locked_price_minor=quote_data.get("locked_price_minor", 0),
            currency=quote_data.get("currency", "INR"),
            issue_date=date.fromisoformat(quote_data["issue_date"]) if quote_data.get("issue_date") else None,
            expiry_date=date.fromisoformat(quote_data["expiry_date"]) if quote_data.get("expiry_date") else None,
            status_bucket=quote_data.get("status_bucket", "Needs Nudge"),
            buyer_objection=quote_data.get("buyer_objection", "unknown"),
            extracted_evidence=json.dumps(quote_data.get("extracted_evidence", {})),
            matched_policies=json.dumps(quote_data.get("matched_policies", [])),
            draft_followup=initial_draft,
            draft_history_json=json.dumps(history),
            policy_warning=quote_data.get("policy_warning"),
            review_state="pending",
            email_message_id=quote_data.get("email_message_id"),
            email_uid=quote_data.get("email_uid"),
        )
        session.add(existing)
        session.flush()
        log_review_action(
            session, "quote", existing.thread_id, "extracted_and_drafted",
            None, existing.status_bucket, actor="AI Agent", quote_id=existing.id
        )
    else:
        existing.status_bucket = quote_data.get("status_bucket", existing.status_bucket)
        existing.expiry_date = date.fromisoformat(quote_data["expiry_date"]) if quote_data.get("expiry_date") else existing.expiry_date
        existing.extracted_evidence = json.dumps(quote_data.get("extracted_evidence", {}))
        existing.matched_policies = json.dumps(quote_data.get("matched_policies", []))
        existing.draft_followup = initial_draft
        existing.policy_warning = quote_data.get("policy_warning")

    session.commit()
    session.refresh(existing)
    return existing


def list_quotes_for_review(session: Session, today_date: date, status_filter: Optional[str] = None) -> List[Quote]:
    query = session.query(Quote).filter(
        (Quote.review_state.in_(["pending", "edited"])) |
        ((Quote.review_state == "snoozed") & (Quote.snooze_until <= today_date))
    )
    if status_filter and status_filter != "ALL":
        query = query.filter_by(status_bucket=status_filter)
    return query.order_by(Quote.id.desc()).all()


def update_quote_draft(session: Session, thread_id: str, new_draft_text: str) -> Quote:
    quote = session.query(Quote).filter_by(thread_id=thread_id).first()
    if not quote:
        raise ValueError(f"Quote {thread_id} not found")

    old_draft = quote.draft_followup
    history = json.loads(quote.draft_history_json or "[]")
    history.append({"version": f"v{len(history) + 1} (Founder Edit)", "text": new_draft_text, "at": utc_now().isoformat()})

    quote.draft_followup = new_draft_text
    quote.draft_history_json = json.dumps(history)
    quote.review_state = "edited"

    log_review_action(
        session, "quote", thread_id, "draft_edited",
        old_value=old_draft[:400], new_value=new_draft_text[:400], quote_id=quote.id
    )
    session.commit()
    session.refresh(quote)
    return quote


def set_quote_review_decision(
    session: Session,
    thread_id: str,
    decision: str,
    final_text: Optional[str] = None,
    snooze_until: Optional[date] = None,
    risk_acknowledged: bool = False,
) -> Quote:
    quote = session.query(Quote).filter_by(thread_id=thread_id).first()
    if not quote:
        raise ValueError(f"Quote {thread_id} not found")

    if decision == "approved" and quote.policy_warning and not risk_acknowledged:
        raise ValueError("Risk acknowledgement required before approving a flagged quote.")

    if final_text is not None and final_text != quote.draft_followup:
        update_quote_draft(session, thread_id, final_text)

    old_state = quote.review_state
    quote.review_state = decision
    if decision == "snoozed":
        quote.snooze_until = snooze_until

    log_review_action(
        session, "quote", thread_id, decision,
        old_value=old_state, new_value=decision, quote_id=quote.id
    )
    session.commit()
    session.refresh(quote)
    return quote


def log_review_action(
    session: Session,
    entity_type: str,
    entity_id: str,
    action: str,
    old_value: Optional[str] = None,
    new_value: Optional[str] = None,
    actor: str = "Founder",
    reason: Optional[str] = None,
    quote_id: Optional[int] = None,
    product_id: Optional[int] = None,
) -> ReviewLog:
    entry = ReviewLog(
        actor=actor,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        old_value=old_value,
        new_value=new_value,
        reason=reason,
        quote_id=quote_id,
        product_id=product_id,
        timestamp=utc_now(),
    )
    session.add(entry)
    session.flush()
    return entry


def get_recent_logs(session: Session, limit: int = 100) -> List[ReviewLog]:
    return session.query(ReviewLog).order_by(ReviewLog.timestamp.desc()).limit(limit).all()