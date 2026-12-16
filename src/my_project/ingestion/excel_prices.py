"""Excel-based product price sheet parser for staged founder confirmation.

Parses .xlsx price sheets via pandas + openpyxl, converts prices to integer minor units
(paise/cents), and stages rows for founder confirmation before calling upsert_product().
"""

import os
from pathlib import Path
from typing import Optional
import pandas as pd
from pydantic import BaseModel, Field


class ProductRow(BaseModel):
    """Parsed product row from Excel price sheet."""
    item_code: str = Field(..., description="Unique product code/SKU")
    name: str = Field(..., description="Product name/description")
    selling_price_minor: int = Field(default=0, ge=0, description="Price in minor units (paise/cents)")
    
    @classmethod
    def from_excel_row(cls, row: pd.Series) -> Optional["ProductRow"]:
        """Create ProductRow from Excel row data."""
        # Extract item_code - try common column names
        item_code = None
        for col in ["Item Code", "SKU", "Code", "Part Number", "Item No.", "item_code"]:
            if col in row.index:
                val = row[col].strip() if isinstance(row[col], str) else str(row[col]).strip()
                if val:
                    item_code = val
                    break
        
        if not item_code:
            return None
        
        # Extract name - try common column names
        name = None
        for col in ["Name", "Description", "Product Name", "Item Name", "name"]:
            if col in row.index:
                val = row[col].strip() if isinstance(row[col], str) else str(row[col]).strip()
                if val:
                    name = val
                    break
        
        # Extract price - try common column names, convert to integer minor units
        selling_price_minor = 0
        for col in ["Price", "Selling Price", "Unit Price", "Cost", "selling_price_minor"]:
            if col in row.index:
                try:
                    val = float(row[col])
                    # Convert to integer (minor units)
                    selling_price_minor = int(round(val))
                    break
                except (ValueError, TypeError):
                    continue
        
        return cls(
            item_code=item_code,
            name=name or "Unknown Product",
            selling_price_minor=selling_price_minor,
        )


def parse_excel_prices(excel_path: str) -> list[ProductRow]:
    """Parse product prices from Excel file.
    
    Args:
        excel_path: Path to .xlsx file
        
    Returns:
        List of ProductRow objects
    """
    if not os.path.exists(excel_path):
        raise FileNotFoundError(f"Excel file not found: {excel_path}")
    
    # Read Excel file with pandas (requires openpyxl for .xlsx)
    df = pd.read_excel(excel_path, engine="openpyxl")
    
    if df.empty:
        return []
    
    product_rows = []
    
    for idx, row in df.iterrows():
        product_row = ProductRow.from_excel_row(row)
        if product_row:
            product_rows.append(product_row)
    
    return product_rows


def validate_price_range(
    price_minor: int,
    min_price_minor: Optional[int] = None,
    max_price_minor: Optional[int] = None
) -> tuple[bool, str]:
    """Validate that a price is within acceptable range.
    
    Args:
        price_minor: Price in minor units to validate
        min_price_minor: Minimum allowed price (None for no minimum)
        max_price_minor: Maximum allowed price (None for no maximum)
        
    Returns:
        Tuple of (is_valid, error_message)
    """
    if min_price_minor is not None and price_minor < min_price_minor:
        return False, f"Price {price_minor} below minimum {min_price_minor}"
    
    if max_price_minor is not None and price_minor > max_price_minor:
        return False, f"Price {price_minor} exceeds maximum {max_price_minor}"
    
    return True, ""


def stage_product_for_confirmation(
    product_row: ProductRow,
    staging_dir: str = "database/staging_products",
) -> dict:
    """Stage a product for founder confirmation.
    
    Args:
        product_row: Parsed product row
        staging_dir: Directory to store staging files
        
    Returns:
        Dict with 'id', 'status', and 'path' keys
    """
    Path(staging_dir).mkdir(parents=True, exist_ok=True)
    
    # Create unique ID for this product
    product_id = f"{product_row.item_code}_{product_row.name[:20]}"
    
    # Save to JSON file
    staging_path = os.path.join(
        staging_dir,
        f"{product_id}.json"
    )
    
    import json
    
    data = {
        "item_code": product_row.item_code,
        "name": product_row.name,
        "selling_price_minor": product_row.selling_price_minor,
        "status": "pending_confirmation",
    }
    
    with open(staging_path, "w") as f:
        json.dump(data, f, indent=2)
    
    return {
        "id": product_id,
        "status": "pending_confirmation",
        "path": staging_path,
    }


def get_pending_confirmations(
    staging_dir: str = "database/staging_products"
) -> list[dict]:
    """Get all products pending founder confirmation.
    
    Args:
        staging_dir: Directory containing staging files
        
    Returns:
        List of dicts with product data and status
    """
    import json
    
    if not os.path.exists(staging_dir):
        return []
    
    pending = []
    
    for filename in os.listdir(staging_dir):
        if filename.endswith(".json"):
            filepath = os.path.join(staging_dir, filename)
            
            with open(filepath, "r") as f:
                data = json.load(f)
                
                if data.get("status") == "pending_confirmation":
                    pending.append(data)
    
    return pending


def confirm_product(
    product_id: str,
    staging_dir: str = "database/staging_products"
) -> bool:
    """Mark a product as confirmed for database upsert.
    
    Args:
        product_id: ID of the product to confirm
        staging_dir: Directory containing staging files
        
    Returns:
        True if successful, False otherwise
    """
    import json
    
    filepath = os.path.join(staging_dir, f"{product_id}.json")
    
    if not os.path.exists(filepath):
        return False
    
    with open(filepath, "r") as f:
        data = json.load(f)
    
    data["status"] = "confirmed"
    
    with open(filepath, "w") as f:
        json.dump(data, f, indent=2)
    
    return True


def reject_product(
    product_id: str,
    reason: Optional[str] = None,
    staging_dir: str = "database/staging_products"
) -> bool:
    """Mark a product as rejected.
    
    Args:
        product_id: ID of the product to reject
        reason: Rejection reason (optional)
        staging_dir: Directory containing staging files
        
    Returns:
        True if successful, False otherwise
    """
    import json
    
    filepath = os.path.join(staging_dir, f"{product_id}.json")
    
    if not os.path.exists(filepath):
        return False
    
    with open(filepath, "r") as f:
        data = json.load(f)
    
    data["status"] = "rejected"
    if reason:
        data["rejection_reason"] = reason
    
    with open(filepath, "w") as f:
        json.dump(data, f, indent=2)
    
    return True
