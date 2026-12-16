"""Business rule engine for quote status and expiration calculations.

Pure Python math - NO AI/LLM involved in price or date calculations.
All numbers, currency, dates, and status logic handled by SQLite + pure Python.

Status Buckets (priority order):
- "Revision Requested": New PDF revision needed
- "Expired": Quote past validity period
- "Expiring Soon": Within 5 days of expiry (Day-25/30 warning)
- "Discount Requested": Discount from locked price
- "No Response in Range": No activity for extended period
- "Needs Nudge": Default status for active quotes
"""

from datetime import datetime, timedelta
from typing import Optional


def calculate_days_elapsed(
    last_activity_date: datetime,
    reference_date: Optional[datetime] = None
) -> int:
    """Calculate days elapsed since last activity.
    
    Args:
        last_activity_date: Date of last quote activity (sent, modified, viewed)
        reference_date: Reference date for calculation (defaults to now)
        
    Returns:
        Number of days elapsed as integer
    """
    if reference_date is None:
        reference_date = datetime.now()
    
    delta = reference_date - last_activity_date
    return delta.days


def check_expiration_warning(
    quote_date: datetime,
    validity_days: int = 30,
    warning_threshold_days: int = 5,
    reference_date: Optional[datetime] = None
) -> tuple[str, str]:
    """Check if quote is approaching expiration.
    
    Args:
        quote_date: Original quote date
        validity_days: Quote validity period (default 30 days)
        warning_threshold_days: Days before expiry to warn (default 5)
        reference_date: Reference date for calculation (defaults to now)
        
    Returns:
        Tuple of (status, message):
            - "valid": No expiration concern
            - "expiring_soon": Within threshold days of expiry
            - "expired": Past validity period
    """
    if reference_date is None:
        reference_date = datetime.now()
    
    # Calculate expiry date based on quote validity
    expiry_date = quote_date + timedelta(days=validity_days)
    days_until_expiry = (expiry_date - reference_date).days
    
    if days_until_expiry <= 0:
        return "expired", f"Quote expired {abs(days_until_expiry)} days ago"
    
    if days_until_expiry <= warning_threshold_days:
        return "expiring_soon", f"Quote expires in {days_until_expiry} days (Day-{validity_days - warning_threshold_days}/{validity_days})"
    
    return "valid", ""


def get_expiration_status_bucket(
    quote_date: datetime,
    validity_days: int = 30,
    last_activity_date: Optional[datetime] = None,
    reference_date: Optional[datetime] = None
) -> str:
    """Determine expiration status bucket.
    
    Args:
        quote_date: Original quote date
        validity_days: Quote validity period (default 30 days)
        last_activity_date: Last activity on the quote
        reference_date: Reference date for calculation
        
    Returns:
        Status bucket string: "Valid", "Expiring Soon (X days left)", "Expired"
    """
    if reference_date is None:
        reference_date = datetime.now()
    
    # Calculate expiry date
    expiry_date = quote_date + timedelta(days=validity_days)
    days_until_expiry = (expiry_date - reference_date).days
    
    if days_until_expiry <= 0:
        return "Expired"
    
    if days_until_expiry <= 5:
        return f"Expiring Soon ({days_until_expiry} days left)"
    
    # Check activity level for valid quotes
    if last_activity_date:
        days_since_activity = calculate_days_elapsed(last_activity_date, reference_date)
        
        if days_since_activity >= 7:
            return "Needs Nudge (no activity in {} days)".format(days_since_activity)
    
    return "Valid"


def check_catalog_price_match(
    quoted_price_minor: int,
    catalog_price_minor: Optional[int],
    tolerance_percent: float = 5.0
) -> tuple[bool, str]:
    """Check if quoted price matches current catalog price.
    
    Args:
        quoted_price_minor: Price quoted in the email (in minor units)
        catalog_price_minor: Current catalog price for same item
        tolerance_percent: Allowed price variance percentage
        
    Returns:
        Tuple of (matches, message)
    """
    if catalog_price_minor is None or catalog_price_minor == 0:
        return True, "No catalog price available"
    
    # Calculate variance
    variance = abs(quoted_price_minor - catalog_price_minor) / catalog_price_minor * 100
    
    if variance <= tolerance_percent:
        return True, f"Price matches catalog (variance {variance:.2f}%)"
    
    discount_or_increase = ((catalog_price_minor - quoted_price_minor) / catalog_price_minor) * 100
    
    if quoted_price_minor < catalog_price_minor:
        message = f"Discount of {discount_or_increase:.1f}% from catalog price"
    else:
        message = f"Price is {discount_or_increase:.1f}% above catalog"
    
    return False, message


def get_discount_status_bucket(quoted_price_minor: int, locked_price_minor: int) -> str:
    """Get discount status bucket.
    
    Args:
        quoted_price_minor: Price in quote
        locked_price_minor: Locked price at time of quote creation
        
    Returns:
        Bucket name: "No Discount", "Discount Requested (X%)"
    """
    if quoted_price_minor == locked_price_minor:
        return "No Discount"
    
    discount_percent = ((locked_price_minor - quoted_price_minor) / locked_price_minor) * 100
    
    if discount_percent > 0:
        return f"Discount Requested ({discount_percent:.1f}%)"
    
    return "Price Increased"


def get_quote_status_bucket(
    expiration_status: str,
    has_discount_request: bool,
    needs_revision: bool,
    days_no_response: Optional[int] = None,
) -> str:
    """Determine overall quote status bucket.
    
    Priority order (highest to lowest):
    1. Revision Requested (needs new PDF)
    2. Expired
    3. Expiring Soon
    4. Discount Requested
    5. No Response in Range
    6. Needs Nudge
    
    Args:
        expiration_status: From check_expiration_warning() or get_expiration_status_bucket()
        has_discount_request: Whether discount was requested
        needs_revision: Whether revision is needed (new PDF)
        days_no_response: Days since last response (for "No Response" bucket)
        
    Returns:
        Status bucket name
    """
    # Priority 1: Revision Requested
    if needs_revision:
        return "Revision Requested"
    
    # Priority 2: Expired
    if expiration_status == "expired":
        return "Expired"
    
    # Priority 3: Expiring Soon
    if expiration_status == "expiring_soon":
        return "Expiring Soon"
    
    # Priority 4: Discount Requested
    if has_discount_request:
        return "Discount Requested"
    
    # Priority 5: No Response in Range (if we have response data)
    if days_no_response is not None and days_no_response >= 14:
        return "No Response in Range"
    
    # Default: Needs Nudge
    return "Needs Nudge"


def check_latest_revision_anchor(quoted_item_code: str, latest_pdf_path: Optional[str]) -> tuple[bool, str]:
    """Check if quote is anchored to latest PDF revision.
    
    Args:
        quoted_item_code: Item code from the quote
        latest_pdf_path: Path to latest version of product PDF
        
    Returns:
        Tuple of (is_latest, message)
    """
    if latest_pdf_path is None:
        return True, "No newer revision available"
    
    # In production, this would compare PDF versions/revision numbers
    # For now, assume quote needs revision if new PDF exists
    return False, f"Newer revision available at {latest_pdf_path}"


def run_all_business_rules(quote_data: dict) -> dict:
    """Run all business rules on a quote and return results.
    
    Args:
        quote_data: Dictionary with quote fields including:
            - issue_date: str (YYYY-MM-DD)
            - validity_days: int
            - quoted_price_minor: int
            - locked_price_minor: int
            - catalog_price_minor: Optional[int]
            - needs_revision: bool
            - has_discount_request: bool
            
    Returns:
        Dictionary with rule results and status bucket
    """
    from datetime import datetime
    
    # Extract fields with defaults
    issue_date = quote_data.get("issue_date", "")
    validity_days = quote_data.get("validity_days", 30)
    quoted_price_minor = quote_data.get("quoted_price_minor", 0)
    locked_price_minor = quote_data.get("locked_price_minor", 0)
    catalog_price_minor = quote_data.get("catalog_price_minor")
    needs_revision = quote_data.get("needs_revision", False)
    has_discount_request = quote_data.get("has_discount_request", False)
    
    # Calculate days elapsed
    if issue_date:
        try:
            issue_date_obj = datetime.strptime(issue_date, "%Y-%m-%d")
            days_elapsed = (datetime.now().date() - issue_date_obj.date()).days
        except ValueError:
            days_elapsed = 0
    else:
        days_elapsed = 0
    
    # Check expiration status
    expiration_status, expiration_message = check_expiration_warning(
        datetime.strptime(issue_date, "%Y-%m-%d") if issue_date else datetime.now(),
        validity_days=validity_days
    )
    
    # Check catalog price match
    catalog_match, catalog_message = check_catalog_price_match(quoted_price_minor, catalog_price_minor)
    
    # Get discount status bucket
    discount_bucket = get_discount_status_bucket(quoted_price_minor, locked_price_minor)
    
    # Determine overall status bucket
    quote_status = get_quote_status_bucket(
        expiration_status=expiration_status,
        has_discount_request=has_discount_request,
        needs_revision=needs_revision,
    )
    
    return {
        "days_elapsed": days_elapsed,
        "expiration_status": expiration_status,
        "expiration_message": expiration_message,
        "catalog_price_match": catalog_match,
        "catalog_message": catalog_message,
        "discount_bucket": discount_bucket,
        "quote_status_bucket": quote_status,
        "needs_revision": needs_revision,
    }


def check_latest_revision_anchor(quoted_item_code: str, latest_pdf_path: Optional[str]) -> tuple[bool, str]:
    """Run all business rules on a quote and return comprehensive status.
    
    Args:
        quote_data: Dict containing quote metadata:
            - quote_date: datetime
            - last_activity_date: datetime (optional)
            - locked_price_minor: int
            - catalog_current_price_minor: int (optional)
            - original_quote_amount: int (optional)
            - current_quote_amount: int (optional)
            - quote_pdf_path: str (optional)
        
    Returns:
        Dict with all rule results and status buckets
    """
    from datetime import datetime
    
    # Extract data with defaults
    quote_date = quote_data.get("quote_date", datetime.now())
    last_activity_date = quote_data.get("last_activity_date")
    locked_price_minor = quote_data.get("locked_price_minor", 0)
    catalog_current_price_minor = quote_data.get("catalog_current_price_minor", 0)
    original_quote_amount = quote_data.get("original_quote_amount", 0)
    current_quote_amount = quote_data.get("current_quote_amount", 0)
    quote_pdf_path = quote_data.get("quote_pdf_path")
    
    # Run individual rules
    expiration_bucket = get_expiration_status_bucket(
        quote_date, last_activity_date, datetime.now()
    )
    
    price_match, price_message = check_catalog_price_match(
        locked_price_minor, catalog_current_price_minor
    )
    
    discount_bucket = get_discount_status_bucket(
        original_quote_amount, current_quote_amount
    ) if (original_quote_amount or current_quote_amount) else "No Discount"
    
    revision_anchor, revision_message = check_latest_revision_anchor(
        quote_pdf_path or "", 90
    ) if quote_pdf_path else (True, "No PDF to check")
    
    # Determine overall status
    overall_status = get_quote_status_bucket(expiration_bucket, price_match, discount_bucket)
    
    return {
        "expiration_bucket": expiration_bucket,
        "price_match": price_match,
        "price_message": price_message,
        "discount_bucket": discount_bucket,
        "revision_anchor": revision_anchor,
        "overall_status": overall_status,
    }
