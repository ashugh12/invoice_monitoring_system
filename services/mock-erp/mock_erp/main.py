"""FastAPI application for the mock ERP.

Endpoints (container port 8000, published on host port 8001):
    GET /po/{po_number}      purchase order header and line items
    GET /vendor/{vendor_id}  vendor master record
    GET /sku/{sku_code}      SKU master record
    GET /health              readiness, including a live database query
"""

import json
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from mock_erp import __version__
from mock_erp.repository import ErpRepository
from mock_erp.schemas import Health, PurchaseOrder, Sku, Vendor

logger = logging.getLogger("mock_erp")


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "service": "mock-erp",
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)


@asynccontextmanager
async def _postgres_lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Imported lazily so tests can build the app without a database driver configured.
    from mock_erp.database import create_pool
    from mock_erp.repository import PostgresErpRepository
    from mock_erp.settings import get_settings

    settings = get_settings()
    configure_logging(settings.log_level)
    pool = create_pool(settings)  # raises -> container exits with a clear error
    app.state.repository = PostgresErpRepository(pool)
    try:
        yield
    finally:
        pool.close()


def get_repository(request: Request) -> ErpRepository:
    return request.app.state.repository


def create_app(lifespan=_postgres_lifespan) -> FastAPI:
    app = FastAPI(title="Mock ERP", version=__version__, lifespan=lifespan)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error: %s", exc)
        return JSONResponse(status_code=500, content={"detail": "internal error"})

    @app.get("/health", response_model=Health)
    def health(repo: ErpRepository = Depends(get_repository)) -> Health:
        return Health(status="ok", database="reachable", vendors=repo.count_vendors())

    @app.get("/po/{po_number}", response_model=PurchaseOrder)
    def get_purchase_order(po_number: str, repo: ErpRepository = Depends(get_repository)) -> PurchaseOrder:
        record = repo.get_purchase_order(po_number.strip().upper())
        if record is None:
            raise HTTPException(status_code=404, detail=f"purchase order {po_number} not found")
        return PurchaseOrder(**record)

    @app.get("/vendor/{vendor_id}", response_model=Vendor)
    def get_vendor(vendor_id: str, repo: ErpRepository = Depends(get_repository)) -> Vendor:
        record = repo.get_vendor(vendor_id.strip().upper())
        if record is None:
            raise HTTPException(status_code=404, detail=f"vendor {vendor_id} not found")
        return Vendor(**record)

    @app.get("/sku/{sku_code}", response_model=Sku)
    def get_sku(sku_code: str, repo: ErpRepository = Depends(get_repository)) -> Sku:
        record = repo.get_sku(sku_code.strip().upper())
        if record is None:
            raise HTTPException(status_code=404, detail=f"sku {sku_code} not found")
        return Sku(**record)

    return app


app = create_app()
