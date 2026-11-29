"""Response contracts of the ERP API. The agent's ErpClient depends on these shapes."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class Vendor(BaseModel):
    vendor_id: str
    vendor_name: str
    country_code: str
    currency: str
    tax_id: str | None = None
    payment_terms: str
    is_active: bool


class Sku(BaseModel):
    sku_code: str
    description: str
    unit_of_measure: str
    standard_price: Decimal
    category: str


class PurchaseOrderLine(BaseModel):
    line_number: int
    item_code: str
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal


class PurchaseOrder(BaseModel):
    po_number: str
    vendor_id: str
    po_date: date
    currency: str
    total_amount: Decimal
    status: str
    line_items: list[PurchaseOrderLine]


class Health(BaseModel):
    status: str
    database: str
    vendors: int
