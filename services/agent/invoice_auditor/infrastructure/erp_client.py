"""HTTP client for the mock-erp service: the only route to ERP data.

Addressed by compose service name and *container* port (http://mock-erp:8000), never by
the host mapping (8001) or localhost. Transient failures are retried with backoff.
"""

import logging
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)


class ErpServiceError(RuntimeError):
    """The ERP answered with a server error or could not be reached."""


class ErpClient:
    def __init__(self, base_url: str, *, timeout: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, max=4),
        retry=retry_if_exception_type((httpx.TransportError, ErpServiceError)),
        reraise=True,
    )
    def _get(self, path: str) -> dict[str, Any] | None:
        response = self._client.get(path)
        if response.status_code == 404:
            return None
        if response.status_code >= 500:
            raise ErpServiceError(f"ERP returned {response.status_code} for {path}")
        response.raise_for_status()
        return response.json()

    def get_purchase_order(self, po_number: str) -> dict[str, Any] | None:
        return self._get(f"/po/{po_number}")

    def get_vendor(self, vendor_id: str) -> dict[str, Any] | None:
        return self._get(f"/vendor/{vendor_id}")

    def get_sku(self, sku_code: str) -> dict[str, Any] | None:
        return self._get(f"/sku/{sku_code}")

    def health(self) -> bool:
        try:
            return self._client.get("/health", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def close(self) -> None:
        self._client.close()
