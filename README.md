# timed-9

An HTTP API created with [Launchpad](https://github.com/siddant-launchpad/launchpad). Your code goes in `main.py`.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/uvicorn main:app --reload    # http://localhost:8000
```

Push to `main` to release. The build tests, scans and signs the image.

`service_kit.py` gives you `/healthz`, `/readyz`, `/metrics` and JSON logs. With a Postgres, the usual `PG*` variables are set and `psycopg.connect()` just works.
