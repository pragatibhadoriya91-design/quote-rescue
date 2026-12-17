from typing import List, Optional
from pydantic import BaseModel, Field


class QuotedItemSchema(BaseModel):
    item_code: str = Field(default="unknown", description="Catalog code if present, else 'unknown'")
    name: str = Field(..., description="Name of the equipment or service")
    quantity: int = Field(default=1, ge=1)
    unit_price_minor: Optional[int] = Field(default=None, description="Unit price in minor units if stated")


class ExtractedQuoteSchema(BaseModel):
    client_name: str = Field(..., description="Client or company name, or 'unknown'")
    client_email: str = Field(default="unknown", description="Client email address, or 'unknown'")
    quoted_items: List[QuotedItemSchema] = Field(default_factory=list)
    total_amount_minor: int = Field(..., ge=0, description="Total quote amount in minor units (e.g. paise/cents)")
    currency: str = Field(default="INR")
    issue_date: str = Field(default="unknown", description="YYYY-MM-DD or 'unknown'")
    validity_days: Optional[int] = Field(default=None, description="Number of days quote is valid")
    buyer_objection: str = Field(default="unknown", description="Exact buyer objection or question, or 'unknown'")
    discount_requested_pct: Optional[float] = Field(default=None, description="Percentage discount asked by buyer, if any")
    exact_excerpt: str = Field(..., description="Verbatim quote/email snippet supporting these facts")


class CatalogRowSchema(BaseModel):
    item_code: str = Field(default="NEW-ITEM")
    name: str
    base_cost_major: float = Field(default=0.0)
    selling_price_major: float = Field(default=0.0)
    currency: str = Field(default="INR")


class CatalogImportSchema(BaseModel):
    items: List[CatalogRowSchema] = Field(default_factory=list)