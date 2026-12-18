"""100% deterministic Python business rules engine (zero LLM math)."""

from datetime import date, datetime, timedelta
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from my_project.db.models import Product, PricePolicy


def _parse_date(val: Any) -> Optional[date]:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if not val or str(val).strip().lower() in {"unknown", "none", "null", "nan"}:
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
    validity_days: Optional[int],
    quoted_total_minor: int,
    quoted_items: List[Dict[str, Any]],
    buyer_objection: str = "unknown",
    discount_requested_pct: Optional[float] = None,
    is_explicitly_rejected: bool = False,
    is_explicitly_accepted: bool = False,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    today = today or date.today()
    issue_dt = _parse_date(issue_date_val)
    validity = int(validity_days) if (validity_days and int(validity_days) > 0) else 30
    warning_day = get_expiry_warning_days(session)

    warn_window_days = max(1, 30 - warning_day) if warning_day < 30 else 5
    if validity < 15:
        warn_window_days = min(warn_window_days, max(1, validity // 3))

    raw_elapsed = (today - issue_dt).days if issue_dt else 0
    days_elapsed = max(0, raw_elapsed)
    expiry_dt = (issue_dt + timedelta(days=validity)) if issue_dt else None
    days_remaining = (expiry_dt - today).days if expiry_dt else None

    is_expired = bool(issue_dt and raw_elapsed > validity)
    is_expiring_soon = bool(issue_dt and days_remaining is not None and 0 <= days_remaining <= warn_window_days)
    has_discount_ask = bool(discount_requested_pct is not None and float(discount_requested_pct) > 0)

    below_margin = False
    margin_notes: List[str] = []
    safe_total_minor = int(quoted_total_minor or 0)

    for item in (quoted_items or []):
        code = str(item.get("item_code", "")).strip()
        if not code or code.lower() == "unknown":
            continue
        cat_item = session.query(Product).filter_by(item_code=code).first()
        if cat_item and (cat_item.base_cost_minor or 0) > 0:
            qty = max(1, int(item.get("quantity", 1) or 1))
            expected_cost = cat_item.base_cost_minor * qty
            raw_unit = item.get("unit_price_minor")
            if raw_unit is not None and int(raw_unit) > 0:
                quoted_line = int(raw_unit) * qty
                if quoted_line < expected_cost:
                    below_margin = True
                    margin_notes.append(f"{code} quoted below base cost.")
            elif len(quoted_items) == 1 and safe_total_minor > 0 and safe_total_minor < expected_cost:
                below_margin = True
                margin_notes.append(f"{code} total is below base cost.")

    warnings: List[str] = []
    if has_discount_ask:
        warnings.append(f"UNAUTHORIZED_DISCOUNT_ASK ({discount_requested_pct}%)")
    if is_expired:
        warnings.append("EXPIRED_QUOTE")
    if below_margin:
        warnings.append("BELOW_BASE_COST")
    if is_expiring_soon and not is_expired:
        warnings.append("EXPIRING_SOON")

    if is_explicitly_accepted or is_explicitly_rejected:
        status_bucket = "Resolved"
        policy_warning = None
    elif has_discount_ask:
        status_bucket = "Discount Requested"
        policy_warning = "; ".join(warnings)
    elif is_expired:
        status_bucket = "Expired - Renewal Needed"
        policy_warning = "; ".join(warnings)
    elif below_margin:
        status_bucket = "Margin Review Needed"
        policy_warning = "; ".join(warnings)
    elif is_expiring_soon:
        status_bucket = "Expiring Soon"
        policy_warning = "; ".join(warnings)
    elif days_elapsed >= 7 and (not buyer_objection or buyer_objection.strip().lower() == "unknown"):
        status_bucket = "No Response Found"
        policy_warning = None
    else:
        status_bucket = "Needs Nudge"
        policy_warning = None

    return {
        "issue_date": issue_dt,
        "expiry_date": expiry_dt,
        "days_elapsed": days_elapsed,
        "days_remaining": days_remaining,
        "validity_days": validity,
        "is_expired": is_expired,
        "is_expiring_soon": is_expiring_soon,
        "has_discount_ask": has_discount_ask,
        "below_margin": below_margin,
        "margin_notes": margin_notes,
        "status_bucket": status_bucket,
        "policy_warning": policy_warning,
        "requires_risk_ack": bool(policy_warning),
    }