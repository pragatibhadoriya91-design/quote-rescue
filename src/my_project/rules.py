from datetime import date, timedelta
from typing import Dict, Any, List
from sqlalchemy.orm import Session

from my_project.db.models import Product, PricePolicy


def _parse_date(val: Any) -> date | None:
    if isinstance(val, date):
        return val
    if not val or str(val).lower() == "unknown":
        return None
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except ValueError:
        return None


def get_expiry_warning_days(session: Session) -> int:
    policy = session.query(PricePolicy).filter_by(policy_key="expiry_warning_days", is_active=True).first()
    return int(policy.numeric_value) if policy else 25


def evaluate_quote_rules(
    session: Session,
    issue_date_val: Any,
    validity_days: int | None,
    quoted_total_minor: int,
    quoted_items: List[Dict[str, Any]],
    buyer_objection: str = "unknown",
    discount_requested_pct: float | None = None,
    today: date | None = None,
) -> Dict[str, Any]:
    """100% deterministic Python rules engine (zero LLM math)."""
    today = today or date.today()
    issue_dt = _parse_date(issue_date_val)
    validity = validity_days if (validity_days and validity_days > 0) else 30
    warning_day = get_expiry_warning_days(session)

    days_elapsed = (today - issue_dt).days if issue_dt else 0
    expiry_dt = (issue_dt + timedelta(days=validity)) if issue_dt else None

    is_expired = bool(issue_dt and days_elapsed > validity)
    is_expiring_soon = bool(issue_dt and warning_day <= days_elapsed <= validity)
    has_discount_ask = bool(discount_requested_pct is not None and discount_requested_pct > 0)

    below_margin = False
    margin_notes: List[str] = []
    for item in quoted_items:
        code = str(item.get("item_code", "")).strip()
        if not code or code.lower() == "unknown":
            continue
        cat_item = session.query(Product).filter_by(item_code=code).first()
        if cat_item and cat_item.base_cost_minor:
            qty = int(item.get("quantity", 1) or 1)
            expected_cost = cat_item.base_cost_minor * qty
            if item.get("unit_price_minor") is not None:
                quoted_line = int(item["unit_price_minor"]) * qty
                if quoted_line < expected_cost:
                    below_margin = True
                    margin_notes.append(f"{code} quoted below base cost.")
            elif len(quoted_items) == 1 and quoted_total_minor < expected_cost:
                below_margin = True
                margin_notes.append(f"{code} total is below base cost.")

    policy_warning = None
    if has_discount_ask:
        status_bucket = "Discount Requested"
        policy_warning = f"UNAUTHORIZED_DISCOUNT_ASK ({discount_requested_pct}%)"
    elif is_expired:
        status_bucket = "Expired - Renewal Needed"
        policy_warning = "EXPIRED_QUOTE"
    elif below_margin:
        status_bucket = "Margin Review Needed"
        policy_warning = "BELOW_BASE_COST"
    elif is_expiring_soon:
        status_bucket = "Expiring Soon"
        policy_warning = "EXPIRING_SOON"
    elif days_elapsed >= 7 and (not buyer_objection or buyer_objection.lower() == "unknown"):
        status_bucket = "No Response Found"
    else:
        status_bucket = "Needs Nudge"

    requires_risk_ack = bool(policy_warning)

    return {
        "issue_date": issue_dt,
        "expiry_date": expiry_dt,
        "days_elapsed": days_elapsed,
        "validity_days": validity,
        "is_expired": is_expired,
        "is_expiring_soon": is_expiring_soon,
        "has_discount_ask": has_discount_ask,
        "below_margin": below_margin,
        "margin_notes": margin_notes,
        "status_bucket": status_bucket,
        "policy_warning": policy_warning,
        "requires_risk_ack": requires_risk_ack,
    }