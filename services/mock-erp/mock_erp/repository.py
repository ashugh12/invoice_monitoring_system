"""SQL access to the erp schema. This is the only code in the stack that reads ERP tables."""

from typing import Any, Protocol

from psycopg_pool import ConnectionPool


class ErpRepository(Protocol):
    def get_vendor(self, vendor_id: str) -> dict[str, Any] | None: ...
    def get_sku(self, sku_code: str) -> dict[str, Any] | None: ...
    def get_purchase_order(self, po_number: str) -> dict[str, Any] | None: ...
    def count_vendors(self) -> int: ...


class PostgresErpRepository:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def get_vendor(self, vendor_id: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            return conn.execute(
                "SELECT vendor_id, vendor_name, country_code, currency, tax_id, payment_terms, is_active "
                "FROM erp.vendors WHERE vendor_id = %s",
                (vendor_id,),
            ).fetchone()

    def get_sku(self, sku_code: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            return conn.execute(
                "SELECT sku_code, description, unit_of_measure, standard_price, category "
                "FROM erp.sku_master WHERE sku_code = %s",
                (sku_code,),
            ).fetchone()

    def get_purchase_order(self, po_number: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            header = conn.execute(
                "SELECT po_number, vendor_id, po_date, currency, total_amount, status "
                "FROM erp.purchase_orders WHERE po_number = %s",
                (po_number,),
            ).fetchone()
            if header is None:
                return None
            lines = conn.execute(
                "SELECT line_number, item_code, description, quantity, unit_price, line_total "
                "FROM erp.po_line_items WHERE po_number = %s ORDER BY line_number",
                (po_number,),
            ).fetchall()
        return {**header, "line_items": lines}

    def count_vendors(self) -> int:
        with self._pool.connection() as conn:
            row = conn.execute("SELECT count(*) AS n FROM erp.vendors").fetchone()
        return int(row["n"]) if row else 0
