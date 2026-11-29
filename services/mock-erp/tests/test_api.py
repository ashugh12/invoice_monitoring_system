"""API contract tests against an in-memory repository (no database needed)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mock_erp.main import create_app


class FakeRepository:
    vendors = {
        "V001": {
            "vendor_id": "V001", "vendor_name": "Global Freight Solutions Ltd", "country_code": "US",
            "currency": "USD", "tax_id": "US-1", "payment_terms": "NET30", "is_active": True,
        }
    }
    skus = {
        "FRT-1001": {
            "sku_code": "FRT-1001", "description": "Ocean freight 40ft container",
            "unit_of_measure": "container", "standard_price": Decimal("2450.0000"), "category": "freight",
        }
    }
    pos = {
        "PO-1001": {
            "po_number": "PO-1001", "vendor_id": "V001", "po_date": date(2026, 9, 20), "currency": "USD",
            "total_amount": Decimal("4900.00"), "status": "OPEN",
            "line_items": [{
                "line_number": 1, "item_code": "FRT-1001", "description": "Ocean freight 40ft container",
                "quantity": Decimal("2"), "unit_price": Decimal("2450.0000"), "line_total": Decimal("4900.00"),
            }],
        }
    }

    def get_vendor(self, vendor_id):
        return self.vendors.get(vendor_id)

    def get_sku(self, sku_code):
        return self.skus.get(sku_code)

    def get_purchase_order(self, po_number):
        return self.pos.get(po_number)

    def count_vendors(self):
        return len(self.vendors)


@asynccontextmanager
async def fake_lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.repository = FakeRepository()
    yield


@pytest.fixture
def client():
    with TestClient(create_app(lifespan=fake_lifespan)) as c:
        yield c


def test_health_reports_database(client):
    body = client.get("/health").json()
    assert body == {"status": "ok", "database": "reachable", "vendors": 1}


def test_purchase_order_includes_line_items(client):
    body = client.get("/po/po-1001").json()  # lookup is case-insensitive
    assert body["vendor_id"] == "V001"
    assert body["line_items"][0]["item_code"] == "FRT-1001"
    assert Decimal(body["line_items"][0]["unit_price"]) == Decimal("2450")


def test_vendor_and_sku_lookup(client):
    assert client.get("/vendor/V001").json()["currency"] == "USD"
    assert client.get("/sku/FRT-1001").json()["unit_of_measure"] == "container"


@pytest.mark.parametrize("path", ["/po/PO-9999", "/vendor/V999", "/sku/NOPE"])
def test_unknown_records_return_404(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert "not found" in response.json()["detail"]
