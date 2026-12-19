# python-automation-kit

[![CI](https://github.com/VividReality/python-automation-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/VividReality/python-automation-kit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

`autokit` is a small set of standard-library Python building blocks for automation services: webhook receivers, integrations between SaaS tools, and scheduled jobs. It covers the parts that are easy to get wrong and tedious to rewrite each time: retrying temporary failures, processing each event only once, keeping failed items for replay, verifying webhook signatures, and keeping personal data out of logs.

It has no third-party dependencies. It needs Python 3.11 or newer.

## Why

Most small automations are a few lines of business logic wrapped in a lot of failure handling. When that handling is missing, the failures are quiet: a webhook arrives twice and a customer gets two emails, an API returns 503 once and an order is lost, or an email address ends up in a log file. This kit puts that handling in one tested place, so a new project starts from it instead of from scratch.

## Demo

`examples/webhook_demo.py` wires the pieces together into a receiver for signed "order paid" webhooks. It runs offline: requests go straight into the WSGI app, and the downstream API is a scripted fake.

```
python -B examples/webhook_demo.py
```

![Terminal output of the webhook demo](docs/demo.png)

The plain-text output is in [`docs/demo-output.txt`](docs/demo-output.txt). In six steps it shows a request that succeeds after two retried 503s, a duplicate delivery being skipped, a bad signature rejected with 401, an invalid payload rejected with 422, a permanent 400 sent to the dead-letter queue, and that queue replayed once the downstream is "fixed". The email address is redacted in every log line. The dead-letter id is a random UUID, so it changes on each run.

## Install

No install is needed to use it from a checkout. To install it into an environment:

```
pip install .
```

## Usage

```python
import json, os

from autokit.errors import PermanentError
from autokit.http import HttpClient
from autokit.idempotency import IdempotencyStore
from autokit.deadletter import DeadLetterQueue
from autokit.retry import retry
from autokit.webhook import Router, verify_signature

SECRET = os.environ["WEBHOOK_SECRET"]
http = HttpClient()                       # 429/5xx -> TransientError, other 4xx -> PermanentError
os.makedirs("var", exist_ok=True)
seen = IdempotencyStore("var/processed.db")
dlq = DeadLetterQueue("var/dead-letters.jsonl")

@retry(max_attempts=4)                    # exponential backoff with jitter, TransientError only
def forward(order):
    http.post_json("https://api.example.com/orders", order)

def handle(request):
    if not verify_signature(SECRET, request["body"], request["headers"].get("x-signature")):
        return 401, {"error": "bad signature"}, None
    event = json.loads(request["body"])
    if not seen.mark(event["id"]):
        return 200, {"status": "duplicate"}, None
    try:
        forward(event["data"])
    except PermanentError as exc:
        dlq.push(event["data"], exc, stage="forward")
    return 200, {"status": "ok"}, None

app = Router()
app.add("POST", "/webhooks/orders", handle)   # any WSGI server, or autokit.server.serve(app)
```

The full, runnable version is `examples/webhook_demo.py`.

### Modules

| Module | What it does |
|---|---|
| `autokit/errors.py` | Error types that decide what happens next: `TransientError` (retry), `PermanentError` (dead-letter), `ValidationError` (reject) |
| `autokit/retry.py` | Retry decorator: exponential backoff with full jitter; sleep, randomness and a retry callback are injectable |
| `autokit/http.py` | JSON-over-HTTPS client on `urllib` that maps status codes to the error types; the transport is injectable |
| `autokit/idempotency.py` | SQLite-backed "seen this event?" store with an atomic `mark` |
| `autokit/deadletter.py` | JSON Lines dead-letter queue with replay that keeps only items that fail again |
| `autokit/webhook.py` | HMAC-SHA256 signing and constant-time verification, and a minimal WSGI router (1 MB body cap, no tracebacks leaked) |
| `autokit/log.py` | JSON log formatter that redacts keys such as `email`, `phone`, `token`, `password` at any depth |
| `autokit/config.py` | Settings from environment variables, with an optional `.env` loader for local use |
| `autokit/clock.py` | Real and fake clocks, so time-based logic can be tested |
| `autokit/server.py` | `wsgiref` server with an exclusive port bind |
| `autokit/testing.py` | `FakeHTTP`, a scripted transport that records requests, for network-free tests |
| `autokit/adapters/` | Slack webhook, SMTP, Twilio SMS, HubSpot contacts, Google Sheets via Apps Script; each has a local file or SQLite twin |

### Starting a new project

`scripts/new_project.py` copies `autokit` into a new folder together with a test skeleton, a systemd unit, a `Procfile` and documentation templates (`templates/`) with the project name filled in.

```
python scripts/new_project.py ../lead-flow --name "Lead Flow" --package leadflow
```

## Design notes

- **Standard library only.** Nothing to install or pin, and it runs wherever Python 3.11 does. The cost is that the HTTP client and router are deliberately minimal.
- **Errors carry the decision.** Code that calls an API does not decide whether to retry; the error type does. `HttpClient` maps 408/425/429/5xx and network errors to `TransientError` and other 4xx to `PermanentError`, and `retry` only retries `TransientError` by default.
- **Everything with side effects is injectable.** The HTTP transport, `sleep`, the random source, the clock and the SMTP connection can all be replaced, which is why the whole test suite runs without network access or real waiting.
- **Failed work is kept, not dropped.** Permanent failures go to a dead-letter file that can be inspected and replayed. Replay rewrites the file atomically and keeps items another process added during the replay.
- **Idempotency is a database constraint.** `mark` is an `INSERT` into a primary-key column, so two concurrent deliveries cannot both win. After a duplicate it rolls back so the SQLite write lock is released (there is a test for this).
- **Spreadsheet formula injection is neutralised.** Values starting with `=`, `+`, `-`, `@`, tab or CR are stored as text in CSV and Sheets output.

## Tests

The tests use `unittest` from the standard library.

```
python -B -m unittest -v
```

Measured on Windows 11 with Python 3.13.2: 36 tests, all passing, in about 2.5 seconds. 28 tests came over with the original kit; 8 were added for this release (log output redaction, tampered-body and oversized-body rejection, retry callback and delay cap, the project scaffolder, and a smoke test of the example). The CI workflow (Ubuntu and Windows, Python 3.11 to 3.13) has not run yet; it will on the first push.

## Project layout

```
autokit/              the library
  adapters/           Slack, SMTP, Twilio, HubSpot, Google Sheets, plus local twins
examples/
  webhook_demo.py     offline end-to-end example
docs/                 demo output (text and PNG)
scripts/
  new_project.py      project scaffolder
templates/            documentation templates and the Apps Script web app used by the scaffolder
tests/
```

## Known limitations

- The adapters for Slack, SMTP, Twilio, HubSpot and Google Sheets are tested against fakes only, not against the live services. API changes on their side would not be caught by this test suite.
- State lives in local files (SQLite and JSON Lines). That suits a single process on one machine; it is not safe for several hosts or for platforms with a temporary filesystem such as Cloud Run without moving the state somewhere durable.
- Dead-letter replay narrows the race with concurrent writers but does not lock the file.
- The router matches exact method and path only. There are no path parameters or middleware.
- Log redaction works on key names. A secret inside a free-text message string is not redacted.
- No async support.

## Future improvements

- A pluggable storage interface for the idempotency store and dead-letter queue (e.g. PostgreSQL).
- File locking for dead-letter replay.
- Optional replay-window check (timestamp in the signed payload) for webhook signatures.
- Type hints throughout and a `mypy` check in CI.

## How this was built

The code in this repository was largely written by AI agents (Claude Code) under my direction. I decided the scope, specified how each part should behave, reviewed the output and the test results, and rejected changes that were wrong. The kit started as shared groundwork for my own small automation projects; this repository is a cleaned, generic copy of it.

## License

MIT. See [LICENSE](LICENSE).
