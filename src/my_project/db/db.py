"""Database engine, safe migrations, money helpers, and CRUD operations."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Optional, List
import json
import re

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, Session
from my_project.db.models import (
    init_db,
    Product,
    PricePolicy,
    IntakeSession,
    Quote,
    ReviewLog,
    utc_now,
)

PROJECT_DIR = Path(__file__).resolve().parent.parent
DB_DIR = PROJECT_DIR / "database"
DB_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DB_DIR / "quote_rescue.db"

engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})
init_db(engine)


def _ensure_schema_migrations(db_engine) -> None:
    """Safely add new nullable columns to existing SQLite databases."""
    inspector = inspect(db_engine)
    if "quotes" in inspector.get_table_names():
        existing_cols = {c["name"] for c in inspector.get_columns("quotes")}
        if "email_subject" not in existing_cols:
            with db_engine.begin() as conn:
                conn.execute(text("ALTER TABLE quotes ADD COLUMN email_subject VARCHAR(300)"))


_ensure_schema_migrations(engine)

session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Session:
    return session_local()


def to_minor_units(amount: Any) -> int:
    """Convert major currency values to exact integer minor units (paise/cents)."""
    if amount is None:
        return 0
    raw = str(amount).strip()
    if not raw or raw.lower() in {"none", "nan", "null", "unknown", "n/a", "-"}:
        return 0
    stripped = re.sub(r"(?i)(?:rs\.?|inr|usd|eur|gbp|₹|\$|€|£|/-)", "", raw)
    stripped = stripped.replace(",", "").strip()
    cleaned = re.sub(r"[^0-9.\-]", "", stripped)
    if not cleaned or cleaned in {"-", ".", "-."}:
        return 0
    try:
        dec = Decimal(cleaned)
        if not dec.is_finite():
            return 0
        return int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return 0


def format_money(minor_units: Optional[int], currency: str = "INR") -> str:
    symbols = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}
    curr = (currency or "INR").upper()
    symbol = symbols.get(curr, f"{curr} ")
    val = int(minor_units or 0)
    return f"{symbol}{val / 100.0:,.2f}"


def _safe_date(val: Any) -> Optional[date]:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if not val:
        return None
    s = str(val).strip()
    if not s or s.lower() in {"unknown", "none", "null", "nan"}:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _normalize_text(text_val: Optional[str]) -> str:
    return (text_val or "").replace("\r\n", "\n").replace("\r", "\n").strip()


# ==================== Numeric Price Policies ====================

def seed_default_policies(session: Session) -> None:
    """Ensure baseline hard numeric threshold rules exist in SQLite."""
    defaults = [
        (
            "expiry_warning_days",
            "Expiry Warning Threshold (30d quote baseline)",
            25.0,
            "Flag quotes with 5 or fewer days remaining (Day 25+ on a 30-day quote) as Expiring Soon.",
            True,
        ),
    ]
    changed = False
    for key, name, val, desc, ack in defaults:
        if not session.query(PricePolicy).filter_by(policy_key=key).first():
            session.add(
                PricePolicy(
                    policy_key=key,
                    policy_name=name,
                    numeric_value=val,
                    rule_description=desc,
                    requires_founder_ack=ack,
                    is_active=True,
                )
            )
            changed = True
    if changed:
        session.commit()


def upsert_price_policy(
    session: Session,
    policy_key: str,
    policy_name: str,
    numeric_value: float,
    rule_description: str,
    requires_founder_ack: bool = True,
) -> PricePolicy:
    policy = session.query(PricePolicy).filter_by(policy_key=policy_key).first()
    if policy:
        old_val = str(policy.numeric_value)
        policy.policy_name = policy_name
        policy.numeric_value = float(numeric_value)
        policy.rule_description = rule_description
        policy.requires_founder_ack = requires_founder_ack
        policy.is_active = True
        if old_val != str(float(numeric_value)):
            log_review_action(
                session,
                "price_policy",
                policy_key,
                "policy_threshold_updated",
                old_val,
                str(float(numeric_value)),
                reason=policy_name,
            )
    else:
        policy = PricePolicy(
            policy_key=policy_key,
            policy_name=policy_name,
            numeric_value=float(numeric_value),
            rule_description=rule_description,
            requires_founder_ack=requires_founder_ack,
            is_active=True,
        )
        session.add(policy)
        log_review_action(
            session,
            "price_policy",
            policy_key,
            "policy_threshold_created",
            None,
            str(float(numeric_value)),
            reason=policy_name,
        )
    session.commit()
    session.refresh(policy)
    return policy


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
    clean_code = item_code.strip()
    clean_name = name.strip()
    cost_int = max(0, int(base_cost_minor or 0))
    price_int = max(0, int(selling_price_minor or 0))
    validity_int = max(1, int(default_validity_days or 30))
    clean_curr = (currency or "INR").strip().upper()

    product = session.query(Product).filter_by(item_code=clean_code).first()

    if product:
        old_cost = product.base_cost_minor
        old_price = product.selling_price_minor
        was_inactive = not product.is_active

        if old_cost != cost_int:
            log_review_action(
                session, "product", clean_code, "cost_updated",
                str(old_cost), str(cost_int), reason=reason, product_id=product.id
            )
        if old_price != price_int:
            log_review_action(
                session, "product", clean_code, "price_updated",
                str(old_price), str(price_int), reason=reason, product_id=product.id
            )
        if was_inactive:
            log_review_action(
                session, "product", clean_code, "product_reactivated",
                "archived", "active", reason=reason, product_id=product.id
            )

        product.name = clean_name
        product.base_cost_minor = cost_int
        product.selling_price_minor = price_int
        product.currency = clean_curr
        product.default_validity_days = validity_int
        product.is_active = True
        product.archived_at = None
        product.updated_at = utc_now()
    else:
        product = Product(
            item_code=clean_code,
            name=clean_name,
            base_cost_minor=cost_int,
            selling_price_minor=price_int,
            currency=clean_curr,
            default_validity_days=validity_int,
            is_active=True,
        )
        session.add(product)
        session.flush()
        log_review_action(
            session, "product", clean_code, "product_created",
            None, f"{clean_name} ({format_money(price_int, clean_curr)})",
            reason=reason, product_id=product.id
        )

    session.commit()
    session.refresh(product)
    return product


def get_active_products(session: Session) -> List[Product]:
    return session.query(Product).filter_by(is_active=True).order_by(Product.item_code).all()


def get_all_products(session: Session) -> List[Product]:
    return session.query(Product).order_by(Product.is_active.desc(), Product.item_code).all()


def get_product_by_code(session: Session, item_code: str) -> Optional[Product]:
    if not item_code:
        return None
    return session.query(Product).filter_by(item_code=item_code.strip()).first()


def archive_product(session: Session, item_code: str, reason: str = "Discontinued") -> bool:
    product = get_product_by_code(session, item_code)
    if not product:
        return False
    if product.is_active:
        product.is_active = False
        product.archived_at = utc_now()
        product.updated_at = utc_now()
        log_review_action(
            session, "product", product.item_code, "product_archived",
            "active", "archived", reason=reason, product_id=product.id
        )
        session.commit()
    return True


# ==================== History Sessions (Left Sidebar) ====================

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
        title=title[:200],
        source_type=source_type[:80],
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
    thread_id = str(quote_data["thread_id"]).strip()
    existing = session.query(Quote).filter_by(thread_id=thread_id).first()
    initial_draft = _normalize_text(quote_data.get("draft_followup", ""))

    # Guard nullable foreign key item_code so SQLite FK checks never fail
    raw_code = (quote_data.get("item_code") or "").strip()
    valid_item_code = raw_code if (raw_code and get_product_by_code(session, raw_code)) else None

    if not valid_item_code and quote_data.get("items"):
        for item in quote_data["items"]:
            cand = str(item.get("item_code", "")).strip()
            if cand and cand.lower() != "unknown" and get_product_by_code(session, cand):
                valid_item_code = cand
                break

    evidence_val = quote_data.get("extracted_evidence", {})
    evidence_json = evidence_val if isinstance(evidence_val, str) else json.dumps(evidence_val, default=str)

    policies_val = quote_data.get("matched_policies", [])
    policies_json = policies_val if isinstance(policies_val, str) else json.dumps(policies_val, default=str)

    items_val = quote_data.get("items", [])
    items_json = items_val if isinstance(items_val, str) else json.dumps(items_val, default=str)

    issue_dt = _safe_date(quote_data.get("issue_date"))
    expiry_dt = _safe_date(quote_data.get("expiry_date"))
    locked_minor = max(0, int(quote_data.get("locked_price_minor") or 0))

    if not existing:
        history = [{"version": "v1 (AI Draft)", "text": initial_draft, "at": utc_now().isoformat()}] if initial_draft else []
        existing = Quote(
            thread_id=thread_id,
            session_id=quote_data.get("session_id"),
            client_name=quote_data.get("client_name") or "unknown",
            client_email=quote_data.get("client_email") or "unknown",
            item_code=valid_item_code,
            items_json=items_json,
            locked_price_minor=locked_minor,
            currency=(quote_data.get("currency") or "INR").upper(),
            issue_date=issue_dt,
            expiry_date=expiry_dt,
            status_bucket=quote_data.get("status_bucket", "Needs Nudge"),
            buyer_objection=quote_data.get("buyer_objection", "unknown"),
            extracted_evidence=evidence_json,
            matched_policies=policies_json,
            draft_followup=initial_draft,
            draft_history_json=json.dumps(history),
            policy_warning=quote_data.get("policy_warning"),
            review_state="pending",
            email_subject=(quote_data.get("email_subject") or "")[:300] or None,
            email_message_id=quote_data.get("email_message_id"),
            email_uid=str(quote_data["email_uid"]) if quote_data.get("email_uid") is not None else None,
        )
        session.add(existing)
        session.flush()
        log_review_action(
            session, "quote", existing.thread_id, "extracted_and_drafted",
            None, existing.status_bucket, actor="AI Agent", quote_id=existing.id
        )
    else:
        if existing.review_state in {"approved", "deleted"}:
            if quote_data.get("email_subject") and not existing.email_subject:
                existing.email_subject = str(quote_data["email_subject"])[:300]
            log_review_action(
                session, "quote", existing.thread_id, "rescan_skipped_finalized",
                existing.review_state, existing.review_state,
                actor="AI Agent", reason="Protected approved/deleted quote from overwrite", quote_id=existing.id
            )
            session.commit()
            session.refresh(existing)
            return existing

        if (existing.locked_price_minor or 0) == 0 and locked_minor > 0:
            existing.locked_price_minor = locked_minor
        if valid_item_code and not existing.item_code:
            existing.item_code = valid_item_code
        existing.status_bucket = quote_data.get("status_bucket", existing.status_bucket)
        existing.buyer_objection = quote_data.get("buyer_objection", existing.buyer_objection)
        if issue_dt:
            existing.issue_date = issue_dt
        if expiry_dt:
            existing.expiry_date = expiry_dt
        existing.extracted_evidence = evidence_json
        existing.matched_policies = policies_json
        existing.items_json = items_json
        existing.policy_warning = quote_data.get("policy_warning")
        if quote_data.get("email_subject"):
            existing.email_subject = str(quote_data["email_subject"])[:300]
        if quote_data.get("email_message_id"):
            existing.email_message_id = quote_data["email_message_id"]
        if quote_data.get("email_uid") is not None:
            existing.email_uid = str(quote_data["email_uid"])

        if existing.review_state == "pending" and initial_draft:
            existing.draft_followup = initial_draft
            history = json.loads(existing.draft_history_json or "[]")
            history.append({"version": f"v{len(history) + 1} (AI Re-Scan)", "text": initial_draft, "at": utc_now().isoformat()})
            existing.draft_history_json = json.dumps(history)
        elif existing.review_state == "edited" and initial_draft:
            log_review_action(
                session, "quote", existing.thread_id, "rescan_preserved_founder_edit",
                None, "Preserved founder-edited draft during re-scan", actor="AI Agent", quote_id=existing.id
            )

    session.commit()
    session.refresh(existing)
    return existing


def get_existing_message_ids(session: Session) -> set[str]:
    rows = session.query(Quote.email_message_id).filter(Quote.email_message_id.isnot(None)).all()
    return {r[0] for r in rows if r[0]}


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

    clean_new = _normalize_text(new_draft_text)
    clean_old = _normalize_text(quote.draft_followup)
    if clean_new == clean_old:
        return quote

    history = json.loads(quote.draft_history_json or "[]")
    history.append({"version": f"v{len(history) + 1} (Founder Edit)", "text": clean_new, "at": utc_now().isoformat()})

    quote.draft_followup = clean_new
    quote.draft_history_json = json.dumps(history)
    quote.review_state = "edited"

    log_review_action(
        session, "quote", thread_id, "draft_edited",
        old_value=clean_old[:400], new_value=clean_new[:400], quote_id=quote.id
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
    valid_decisions = {"approved", "snoozed", "deleted", "pending"}
    if decision not in valid_decisions:
        raise ValueError(f"Invalid decision '{decision}'. Must be one of {sorted(valid_decisions)}.")

    quote = session.query(Quote).filter_by(thread_id=thread_id).first()
    if not quote:
        raise ValueError(f"Quote {thread_id} not found")

    if decision == "approved" and quote.policy_warning and not risk_acknowledged:
        raise ValueError("Risk acknowledgement required before approving a flagged quote.")

    if decision == "snoozed" and snooze_until is None:
        raise ValueError("snooze_until date is required when snoozing a quote.")

    original_state = quote.review_state

    if decision != "deleted" and final_text is not None:
        clean_final = _normalize_text(final_text)
        clean_current = _normalize_text(quote.draft_followup)
        if clean_final != clean_current:
            update_quote_draft(session, thread_id, clean_final)

    quote.review_state = decision
    if decision == "snoozed":
        quote.snooze_until = snooze_until
    elif decision in {"approved", "deleted"}:
        quote.snooze_until = None

    reason = f"Risk acknowledged for {quote.policy_warning}" if (decision == "approved" and quote.policy_warning) else None
    log_review_action(
        session, "quote", thread_id, decision,
        old_value=original_state, new_value=decision, reason=reason, quote_id=quote.id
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