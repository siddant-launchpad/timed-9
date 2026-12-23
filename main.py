"""timed-9: an HTTP API. Replace the example route with your own."""
import logging
import os

import psycopg
from fastapi import HTTPException

from service_kit import SERVICE, create_app, log_event

# Launchpad sets PGHOST and the other PG* variables when the service has a Postgres. psycopg reads them by itself.
HAS_DB = bool(os.getenv("PGHOST"))


def ready():
    if HAS_DB:
        with psycopg.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS visits (id int PRIMARY KEY, total bigint NOT NULL)")


app = create_app(ready=ready)


@app.get("/")
def home():
    """Example: says hello, and counts visits if there is a database."""
    if not HAS_DB:
        return {"service": SERVICE}
    try:
        with psycopg.connect() as conn:
            total = conn.execute("INSERT INTO visits VALUES (1, 1) ON CONFLICT (id) DO UPDATE"
                                 " SET total = visits.total + 1 RETURNING total").fetchone()[0]
    except psycopg.OperationalError as exc:
        log_event("database unavailable", logging.ERROR, error=type(exc).__name__)
        raise HTTPException(503, "database unavailable") from exc
    return {"service": SERVICE, "visits": total}
