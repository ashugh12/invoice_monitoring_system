"""Connection pool for the erp schema (read-only role)."""

import logging

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from mock_erp.settings import Settings

logger = logging.getLogger(__name__)


def create_pool(settings: Settings) -> ConnectionPool:
    """Open the pool and fail immediately if the database is unreachable.

    A service that cannot reach its dependency must not start in a broken state.
    """
    pool = ConnectionPool(
        conninfo=settings.database_dsn,
        min_size=1,
        max_size=settings.db_pool_max_size,
        kwargs={"row_factory": dict_row, "autocommit": True},
        open=False,
        name="erp-pool",
    )
    pool.open(wait=True, timeout=settings.db_connect_timeout_seconds * 3)
    with pool.connection() as conn:
        conn.execute("SELECT 1 FROM erp.vendors LIMIT 1")
    logger.info("connected to erp schema at %s:%s", settings.postgres_host, settings.postgres_port)
    return pool
