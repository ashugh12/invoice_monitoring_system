"""PostgreSQL connection pools.

Two pools, same role (agent_rw), different search_path:
  * application pool -> audit schema (business record)
  * checkpoint pool  -> langgraph schema (LangGraph PostgresSaver working memory)
"""

import logging

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)


def _open(dsn: str, *, name: str, max_size: int, search_path: str, timeout: float, checkpoint: bool) -> ConnectionPool:
    kwargs: dict = {"autocommit": True, "row_factory": dict_row, "options": f"-c search_path={search_path}"}
    if checkpoint:
        kwargs["prepare_threshold"] = 0  # required by langgraph-checkpoint-postgres
    pool = ConnectionPool(conninfo=dsn, min_size=1, max_size=max_size, kwargs=kwargs, open=False, name=name)
    pool.open(wait=True, timeout=timeout)
    return pool


def create_app_pool(dsn: str, *, max_size: int, timeout: float) -> ConnectionPool:
    pool = _open(dsn, name="audit-pool", max_size=max_size, search_path="audit", timeout=timeout, checkpoint=False)
    with pool.connection() as conn:
        conn.execute("SELECT 1 FROM audit.invoice_audit LIMIT 1")
    logger.info("connected to postgres (audit schema)")
    return pool


def create_checkpoint_pool(dsn: str, *, timeout: float) -> ConnectionPool:
    return _open(dsn, name="checkpoint-pool", max_size=4, search_path="langgraph", timeout=timeout, checkpoint=True)
