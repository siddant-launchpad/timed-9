"""Probes, metrics and fault switches. Your own tests go in a separate file."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

import service_kit

TOKEN = {"X-Fault-Token": "secret"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("FAULTS_TOKEN", "secret")
    app = service_kit.create_app()
    app.get("/hello")(lambda: "hi")
    return TestClient(app)


def test_probes_and_metrics(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    client.get("/hello")
    assert 'path="/hello",service="service",status="200"' in client.get("/metrics").text


def test_not_ready_hides_the_reason():
    def ready():
        raise ConnectionError("password=hunter2")
    answer = TestClient(service_kit.create_app(ready=ready)).get("/readyz")
    assert answer.status_code == 503 and "hunter2" not in answer.text


def test_faults_need_the_token(client, monkeypatch):
    assert client.post("/faults/errors").status_code == 403
    assert client.get("/faults", headers={"X-Fault-Token": "wrong"}).status_code == 403
    assert client.post("/faults/nope", headers=TOKEN).status_code == 404
    monkeypatch.delenv("FAULTS_TOKEN")   # no token configured = no switches, not open switches
    assert client.post("/faults/errors", headers={"X-Fault-Token": ""}).status_code == 404


def test_errors_fault_breaks_requests_but_not_probes(client):
    client.post("/faults/errors", headers=TOKEN)
    assert 500 in {client.get("/hello").status_code for _ in range(40)}
    assert all(client.get("/healthz").status_code == 200 for _ in range(20))
    client.post("/faults/errors?seconds=0", headers=TOKEN)
    assert all(client.get("/hello").status_code == 200 for _ in range(20))


def test_faults_end_on_their_own(client, monkeypatch):
    client.post("/faults/errors?seconds=60", headers=TOKEN)
    faults = client.app.state.faults
    assert faults.on("errors")
    now = service_kit.time.monotonic()
    monkeypatch.setattr(service_kit.time, "monotonic", lambda: now + 61)
    assert not faults.on("errors")
    assert client.post("/faults/errors?seconds=601", headers=TOKEN).status_code == 422   # longer than allowed


def test_bad_release_from_config(monkeypatch):
    monkeypatch.setenv("FAULTS_ON_START", "errors")
    assert service_kit.create_app().state.faults.on("errors")
    monkeypatch.setenv("FAULTS_ON_START", "crash")
    with pytest.raises(SystemExit):
        service_kit.create_app()


def test_switching_a_fault_is_not_logged(client, caplog):
    with caplog.at_level("INFO"):
        client.post("/faults/latency", headers=TOKEN)
    assert not [r for r in caplog.records if r.name == service_kit.SERVICE]


def test_logs_are_json():
    record = logging.LogRecord("x", logging.INFO, "f", 1, "hello", None, None)
    record.fields = {"status": 200}
    line = json.loads(service_kit.JsonFormatter().format(record))
    assert line["msg"] == "hello" and line["status"] == 200
