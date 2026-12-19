"""End-to-end example: a signed-webhook receiver built from autokit parts. Runs offline.

    python -B examples/webhook_demo.py

An imaginary shop sends "order.paid" webhooks. For each one the receiver:
  1. checks the HMAC-SHA256 signature           (autokit.webhook)
  2. validates the payload                       (autokit.errors.ValidationError -> 422)
  3. skips events it has already processed       (autokit.idempotency)
  4. forwards the order to a downstream API,
     retrying temporary failures with backoff    (autokit.retry + autokit.http)
  5. dead-letters permanent failures             (autokit.deadletter)

No network is used: requests are passed straight to the WSGI app, and the downstream API is
autokit.testing.FakeHTTP with scripted responses. Retry delays are computed but not slept.
"""
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # run from a checkout without installing

from autokit.deadletter import DeadLetterQueue  # noqa: E402
from autokit.errors import PermanentError, TransientError, ValidationError  # noqa: E402
from autokit.http import HttpClient  # noqa: E402
from autokit.idempotency import IdempotencyStore  # noqa: E402
from autokit.log import redact  # noqa: E402
from autokit.retry import retry  # noqa: E402
from autokit.testing import FakeHTTP  # noqa: E402
from autokit.webhook import Router, sign, verify_signature  # noqa: E402

SECRET = "demo-signing-secret"          # a real service reads this from its environment
DOWNSTREAM = "https://fulfilment.example/api/orders"


def say(tag, text):
    print(f"  {tag:<9} {text}")


def build_app(http, idem, dlq):
    def on_retry(attempt, exc, delay):
        say("retry", f"attempt {attempt} failed ({exc}); next try in {delay:.2f}s")

    @retry(max_attempts=4, base_delay=0.5, sleep=lambda s: None, rng=lambda: 1.0, on_retry=on_retry)
    def forward(order):
        return http.post_json(DOWNSTREAM, order)

    def validate(event):
        data = event.get("data") or {}
        missing = [f for f in ("order_id", "email", "total") if f not in data]
        if not event.get("id") or missing:
            raise ValidationError("invalid event", fields={f: "required" for f in missing})
        return data

    def handle(request):
        if not verify_signature(SECRET, request["body"], request["headers"].get("x-signature")):
            say("reject", "signature check failed")
            return 401, {"error": "bad signature"}, None
        event = json.loads(request["body"])
        try:
            order = validate(event)
        except ValidationError as exc:
            say("reject", f"validation failed: {exc.fields}")
            return 422, {"error": "invalid", "fields": exc.fields}, None
        say("log", json.dumps(redact({"event": event["id"], "data": order})))
        if not idem.mark(event["id"]):
            say("skip", f"{event['id']} already processed")
            return 200, {"status": "duplicate"}, None
        try:
            forward(order)
        except PermanentError as exc:
            entry = dlq.push(order, exc, stage="forward")
            say("dead", f"permanent failure, stored in dead-letter queue ({exc})")
            return 202, {"status": "dead-lettered", "id": entry}, None
        except TransientError as exc:
            idem.unmark(event["id"])  # let the sender's own redelivery try again
            say("give up", f"still failing after retries: {exc}")
            return 503, {"error": "try again later"}, None
        say("ok", f"order {order['order_id']} forwarded")
        return 200, {"status": "processed"}, None

    app = Router()
    app.add("POST", "/webhooks/orders", handle)
    return app


def deliver(app, title, event, secret=SECRET):
    body = json.dumps(event).encode("utf-8")
    environ = {"REQUEST_METHOD": "POST", "PATH_INFO": "/webhooks/orders", "CONTENT_LENGTH": str(len(body)),
               "HTTP_X_SIGNATURE": "sha256=" + sign(secret, body), "wsgi.input": io.BytesIO(body)}
    print(f"\n> {title}")
    status = []
    out = app(environ, lambda s, h: status.append(s))
    say("response", f"{status[0]}  {out[0].decode('utf-8')}")


def order(event_id, order_id, total, email="buyer@example.com"):
    return {"id": event_id, "type": "order.paid", "data": {"order_id": order_id, "email": email, "total": total}}


def main():
    # Downstream script, consumed in order: 503, 503, 200 (order 1001); 400 (order 1002); 200 (DLQ replay).
    fake = FakeHTTP().queue(503).queue(503).queue(200, {"accepted": True}).queue(400, {"error": "unknown SKU"})
    http = HttpClient(transport=fake)
    with tempfile.TemporaryDirectory() as tmp:
        idem = IdempotencyStore(str(Path(tmp) / "processed.db"))
        dlq = DeadLetterQueue(Path(tmp) / "dead-letters.jsonl")
        app = build_app(http, idem, dlq)

        print("autokit webhook demo (offline; downstream API is a scripted fake)")
        deliver(app, "1. order 1001 paid; downstream is briefly unavailable", order("evt_001", 1001, 42.50))
        deliver(app, "2. same event delivered again by the sender", order("evt_001", 1001, 42.50))
        deliver(app, "3. request signed with the wrong secret", order("evt_002", 1002, 10.00), secret="wrong")
        deliver(app, "4. event missing required fields", {"id": "evt_003", "type": "order.paid",
                                                         "data": {"order_id": 1003}})
        deliver(app, "5. order 1002 paid; downstream rejects it permanently", order("evt_004", 1002, 19.99))

        print("\n> 6. downstream fixed; replay the dead-letter queue")
        say("queue", f"{len(dlq.items())} item(s) waiting")
        fake.queue(200, {"accepted": True})
        ok, left = dlq.replay(lambda payload: http.post_json(DOWNSTREAM, payload))
        say("replay", f"{ok} succeeded, {left} still failing")

        print("\nSummary")
        say("calls", f"{len(fake.requests)} downstream requests: "
                     + ", ".join(str(json.loads(r['data'])['order_id']) for r in fake.requests))
        say("stored", f"{len(dlq.items())} item(s) left in the dead-letter queue")
        idem.close()


if __name__ == "__main__":
    main()
