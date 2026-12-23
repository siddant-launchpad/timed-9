from contextlib import nullcontext
from types import SimpleNamespace

import psycopg
from fastapi.testclient import TestClient

import main

client = TestClient(main.app)


def test_home():
    assert client.get("/").json()["service"]


def test_home_counts_visits(monkeypatch):
    conn = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: [7]))
    monkeypatch.setattr(main, "HAS_DB", True)
    monkeypatch.setattr(main.psycopg, "connect", lambda: nullcontext(conn))
    assert client.get("/").json()["visits"] == 7


def test_database_down_is_a_503(monkeypatch):
    def down():
        raise psycopg.OperationalError("connection refused")
    monkeypatch.setattr(main, "HAS_DB", True)
    monkeypatch.setattr(main.psycopg, "connect", down)
    assert client.get("/").status_code == 503
    assert client.get("/readyz").status_code == 503
    assert client.get("/healthz").status_code == 200   # restarting us would not fix the database
