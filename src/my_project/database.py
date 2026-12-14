from pathlib import Path
from typing import Optional
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from my_project.models import (
    Base,
    EquipmentCatalog,
    PricePolicy,
    PriceAuditLog,
    utc_now,
)

DB_PATH = Path("quote_rescue.db")
DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db() -> None:
    """Create all 5 tables in quote_rescue.db if they don't exist."""
    Base.metadata.create_all(bind=engine)


def get_session() -> Session:
    return SessionLocal()


# ==========================================
# INTEGER MONEY HELPERS (Zero Float Bugs)
# ==========================================

def to_minor_units(amount: float | int | str) -> int:
    """Convert major currency (e.g. 45000.00) to integer minor units (4500000)."""
    clean_str = str(amount).replace(",", "").replace("₹", "").replace("$", "").replace("€", "").strip()
    return int(round(float(clean_str) * 100))


def format_money(minor_units: int, currency: str = "INR") -> str:
    """Format integer minor units back to readable currency for UI display only."""
    symbols = {"INR": "₹", "USD": "$", "EUR": "€"}
    symbol = symbols.get(currency.upper(), f"{currency} ")
    major = minor_units / 100.0
    return f"{symbol}{major:,.2f}"


# ==========================================
# STRICT CRUD & AUDIT TRAIL HELPERS
# ==========================================

def upsert_equipment_item(
    session: Session,
    item_code: str,
    name: str,
    base_cost_minor: int,
    selling_price_minor: int,
    currency: str = "INR",
    reason: str = "Catalog import/update",
) -> EquipmentCatalog:
    """Insert a new item or update an existing one while logging price changes."""
    existing = session.query(EquipmentCatalog).filter_by(item_code=item_code).first()
    if existing:
        if existing.base_cost_minor != base_cost_minor:
            session.add(PriceAuditLog(
                entity_type="equipment_catalog",
                entity_id=existing.id,
                field_changed="base_cost_minor",
                old_value=str(existing.base_cost_minor),
                new_value=str(base_cost_minor),
                reason=reason,
            ))
            existing.base_cost_minor = base_cost_minor

        if existing.selling_price_minor != selling_price_minor:
            session.add(PriceAuditLog(
                entity_type="equipment_catalog",
                entity_id=existing.id,
                field_changed="selling_price_minor",
                old_value=str(existing.selling_price_minor),
                new_value=str(selling_price_minor),
                reason=reason,
            ))
            existing.selling_price_minor = selling_price_minor

        existing.name = name
        existing.currency = currency
        session.commit()
        session.refresh(existing)
        return existing

    new_item = EquipmentCatalog(
        item_code=item_code,
        name=name,
        base_cost_minor=base_cost_minor,
        selling_price_minor=selling_price_minor,
        currency=currency,
        is_active=True,
    )
    session.add(new_item)
    session.commit()
    session.refresh(new_item)
    return new_item


def soft_archive_equipment(session: Session, item_code: str, reason: str = "Discontinued") -> Optional[EquipmentCatalog]:
    """Soft-delete only: sets is_active=False and records archived_at."""
    item = session.query(EquipmentCatalog).filter_by(item_code=item_code).first()
    if not item:
        return None
    if item.is_active:
        item.is_active = False
        item.archived_at = utc_now()
        session.add(PriceAuditLog(
            entity_type="equipment_catalog",
            entity_id=item.id,
            field_changed="is_active",
            old_value="True",
            new_value="False",
            reason=reason,
        ))
        session.commit()
        session.refresh(item)
    return item


def upsert_policy(
    session: Session,
    policy_key: str,
    policy_name: str,
    numeric_value: float,
    rule_description: str,
    requires_founder_ack: bool = True,
) -> PricePolicy:
    existing = session.query(PricePolicy).filter_by(policy_key=policy_key).first()
    if existing:
        if existing.numeric_value != numeric_value:
            session.add(PriceAuditLog(
                entity_type="price_policies",
                entity_id=existing.id,
                field_changed="numeric_value",
                old_value=str(existing.numeric_value),
                new_value=str(numeric_value),
                reason="Policy numeric threshold updated",
            ))
            existing.numeric_value = numeric_value
        existing.policy_name = policy_name
        existing.rule_description = rule_description
        existing.requires_founder_ack = requires_founder_ack
        existing.is_active = True
        session.commit()
        session.refresh(existing)
        return existing

    policy = PricePolicy(
        policy_key=policy_key,
        policy_name=policy_name,
        numeric_value=numeric_value,
        rule_description=rule_description,
        requires_founder_ack=requires_founder_ack,
        is_active=True,
    )
    session.add(policy)
    session.commit()
    session.refresh(policy)
    return policy