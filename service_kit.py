"""What every Launchpad service needs: JSON logs, /metrics, probes and fault switches. Your own code goes in main.py."""
import asyncio
import json
import logging
import os
import random
import secrets
import sys
import threading
import time
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

SERVICE = os.getenv("SERVICE_NAME", "service")
MAX_FAULT_SECONDS = 600

REQUESTS = Counter("http_requests_total", "HTTP requests", ["service", "method", "path", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["service", "method", "path"])


# ---- logs: one JSON object per line on stdout ----
class JsonFormatter(logging.Formatter):
    def format(self, record):
        entry = {"ts": self.formatTime(record), "level": record.levelname, "service": SERVICE,
                 "msg": record.getMessage()}
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
log = logging.getLogger(SERVICE)


def log_event(msg, level=logging.INFO, exc_info=None, **fields):
    log.log(level, msg, exc_info=exc_info, extra={"fields": fields})


# ---- faults: break the service on purpose, to test alerts and healing ----
class Faults:
    """Every fault has an end time, so a forgotten one stops on its own. They live in memory: a restart clears them."""

    def __init__(self, names):
        self.until = dict.fromkeys(names, 0.0)

    def on(self, name):
        return time.monotonic() < self.until[name]

    def switch(self, name, seconds):
        already_on = self.on(name)
        self.until[name] = time.monotonic() + seconds
        if name == "memory_leak" and seconds and not already_on:
            threading.Thread(target=self._leak, daemon=True).start()
        if name == "crash" and seconds:
            threading.Timer(0.5, os._exit, (1,)).start()   # after the answer has been sent

    def _leak(self):
        leaked = []
        while self.on("memory_leak"):
            leaked.append(b"\x01" * 5 * 1024 * 1024)   # 5 MiB/s, written so it really uses memory
            time.sleep(1)

    def remaining(self):
        return {name: max(0, round(until - time.monotonic())) for name, until in self.until.items()}


def require_token(x_fault_token: Annotated[str, Header()] = ""):
    token = os.getenv("FAULTS_TOKEN", "")
    if not token:   # no token set = the switches don't exist
        raise HTTPException(404)
    if not secrets.compare_digest(token.encode(), x_fault_token.encode()):
        raise HTTPException(403, "wrong or missing X-Fault-Token")


# ---- the app ----
def create_app(ready=lambda: None, extra_faults=(), lifespan=None):
    """`ready` raises an exception while the service can't work, for example when its database is unreachable."""
    app = FastAPI(title=SERVICE, lifespan=lifespan)
    faults = app.state.faults = Faults(["latency", "errors", "memory_leak", "crash", *extra_faults])
    # A bad release for testing canaries: set in the GitOps repo, for example FAULTS_ON_START=errors
    for name in filter(None, os.getenv("FAULTS_ON_START", "").split(",")):
        if name == "crash":
            sys.exit(1)
        faults.switch(name, MAX_FAULT_SECONDS)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        # probes, scrapes and the switches themselves are never broken and never logged
        quiet = request.url.path in ("/healthz", "/readyz", "/metrics") or request.url.path.startswith("/faults")
        start = time.perf_counter()
        if not quiet and faults.on("latency"):
            await asyncio.sleep(2)
        try:
            response = await call_next(request)
        except Exception as exc:
            log_event("unhandled error", logging.ERROR, exc_info=exc, path=request.url.path)
            response = Response("Internal Server Error", status_code=500)
        if not quiet and faults.on("errors") and random.random() < 0.5:
            response = Response("Internal Server Error", status_code=500)
        route = request.scope.get("route")   # the pattern, not the raw path: /items/{id} is one time series
        path = route.path if route else "unmatched"
        duration = time.perf_counter() - start
        REQUESTS.labels(SERVICE, request.method, path, response.status_code).inc()
        LATENCY.labels(SERVICE, request.method, path).observe(duration)
        if not quiet:
            log_event("request", method=request.method, path=request.url.path, status=response.status_code,
                      duration_ms=round(duration * 1000, 1))
        return response

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz(response: Response):
        try:
            ready()
            return {"status": "ready"}
        except Exception as exc:
            log_event("not ready", logging.WARNING, error=type(exc).__name__)   # the text could hold connection details
            response.status_code = 503
            return {"status": "not ready"}

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/faults", include_in_schema=False, dependencies=[Depends(require_token)])
    def list_faults():
        return faults.remaining()

    # The change is not logged: the healing AI reads the logs, and the line would hand it the answer.
    @app.post("/faults/{name}", include_in_schema=False, dependencies=[Depends(require_token)])
    def set_fault(name: str, seconds: Annotated[int, Query(ge=0, le=MAX_FAULT_SECONDS)] = 300):
        """seconds=0 switches it off."""
        if name not in faults.until:
            raise HTTPException(404, f"unknown fault, choose from {list(faults.until)}")
        faults.switch(name, seconds)
        return faults.remaining()

    return app
