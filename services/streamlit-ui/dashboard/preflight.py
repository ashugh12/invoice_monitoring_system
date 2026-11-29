"""Start-up check run before Streamlit: fail clearly if the database or agent is unreachable,
instead of serving a dashboard that can only show errors."""

import sys
import time

import httpx
import psycopg

from dashboard.settings import get_settings


def main(attempts: int = 10, delay: float = 3.0) -> int:
    settings = get_settings()
    for attempt in range(1, attempts + 1):
        problems = []
        try:
            with psycopg.connect(settings.database_dsn) as conn:
                conn.execute("SELECT 1 FROM audit.invoice_audit LIMIT 1")
        except psycopg.Error as exc:
            problems.append(f"postgres ({settings.postgres_host}:{settings.postgres_port}): {exc}".strip())
        try:
            httpx.get(f"{settings.agent_url.rstrip('/')}/health", timeout=5).raise_for_status()
        except httpx.HTTPError as exc:
            problems.append(f"agent ({settings.agent_url}): {exc}")
        if not problems:
            print("preflight ok: postgres and agent reachable", flush=True)
            return 0
        print(f"preflight attempt {attempt}/{attempts} failed: {'; '.join(problems)}", file=sys.stderr, flush=True)
        time.sleep(delay)
    return 1


if __name__ == "__main__":
    sys.exit(main())
