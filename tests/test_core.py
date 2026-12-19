import io
import json
import smtplib
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from autokit.adapters.crm import HubSpotCRM, LocalCRM
from autokit.adapters.notify import MultiNotifier, OutboxNotifier, SlackWebhookNotifier, SMTPEmailNotifier
from autokit.adapters.sheets import AppsScriptSheetsStore, CSVStore
from autokit.adapters.sms import OutboxSMS, TwilioSMS
from autokit.clock import FakeClock
from autokit.config import Config, ConfigError
from autokit.deadletter import DeadLetterQueue
from autokit.errors import PermanentError, TransientError
from autokit.http import HttpClient
from autokit.idempotency import IdempotencyStore
from autokit.log import redact
from autokit.retry import retry
from autokit.testing import FakeHTTP
from autokit.webhook import Router, sign, verify_signature


class RetryTests(unittest.TestCase):
    def test_retries_transient_then_succeeds(self):
        calls, sleeps = [], []

        @retry(max_attempts=3, sleep=sleeps.append, rng=lambda: 1.0)
        def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise TransientError("boom")
            return "ok"
        self.assertEqual(flaky(), "ok")
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [0.5, 1.0])  # exponential backoff

    def test_gives_up_after_max_attempts(self):
        @retry(max_attempts=2, sleep=lambda s: None)
        def always():
            raise TransientError("down")
        with self.assertRaises(TransientError):
            always()

    def test_does_not_retry_permanent(self):
        calls = []

        @retry(max_attempts=5, sleep=lambda s: None)
        def bad():
            calls.append(1)
            raise PermanentError("401")
        with self.assertRaises(PermanentError):
            bad()
        self.assertEqual(len(calls), 1)


class HttpTests(unittest.TestCase):
    def test_status_mapping(self):
        fake = FakeHTTP().queue(503).queue(400, "bad").queue(200, {"a": 1})
        http = HttpClient(transport=fake)
        with self.assertRaises(TransientError):
            http.get_json("https://x.test")
        with self.assertRaises(PermanentError):
            http.get_json("https://x.test")
        self.assertEqual(http.get_json("https://x.test"), {"a": 1})


class DeadLetterTests(unittest.TestCase):
    def test_push_and_replay(self):
        with tempfile.TemporaryDirectory() as d:
            dlq = DeadLetterQueue(Path(d) / "dlq.jsonl")
            dlq.push({"n": 1}, PermanentError("x"), stage="crm")
            dlq.push({"n": 2}, PermanentError("y"), stage="crm")

            def handler(p):
                if p["n"] == 2:
                    raise TransientError("still down")
            ok, left = dlq.replay(handler)
            self.assertEqual((ok, left), (1, 1))
            self.assertEqual(dlq.items()[0]["payload"], {"n": 2})
            self.assertEqual(dlq.items()[0]["retries"], 1)


class IdempotencyTests(unittest.TestCase):
    def test_mark_once(self):
        s = IdempotencyStore()
        self.assertTrue(s.mark("k"))
        self.assertFalse(s.mark("k"))
        self.assertTrue(s.seen("k"))


class WebhookTests(unittest.TestCase):
    def test_signature(self):
        body = b'{"a":1}'
        self.assertTrue(verify_signature("s3cret", body, sign("s3cret", body)))
        self.assertTrue(verify_signature("s3cret", body, "sha256=" + sign("s3cret", body)))
        self.assertFalse(verify_signature("s3cret", body, sign("other", body)))
        self.assertFalse(verify_signature("s3cret", body, None))

    def test_router(self):
        r = Router()
        r.add("POST", "/hook", lambda req: (200, {"len": len(req["body"])}, None))
        body = b"hello"
        env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/hook", "CONTENT_LENGTH": "5", "wsgi.input": io.BytesIO(body)}
        status = []
        out = r(env, lambda s, h: status.append(s))
        self.assertEqual(status[0], "200 OK")
        self.assertEqual(json.loads(out[0]), {"len": 5})
        r({"REQUEST_METHOD": "GET", "PATH_INFO": "/nope", "wsgi.input": io.BytesIO(b"")}, lambda s, h: status.append(s))
        self.assertEqual(status[1], "404 Not Found")


class AdapterTests(unittest.TestCase):
    def test_slack_requires_slack_url(self):
        with self.assertRaises(PermanentError):
            SlackWebhookNotifier("https://evil.test/hook")
        fake = FakeHTTP()
        SlackWebhookNotifier("https://hooks.slack.com/services/T/B/X", HttpClient(fake)).send("New lead", "Jane")
        self.assertIn("New lead", fake.json_bodies()[0]["text"])

    def test_smtp_auth_failure_is_permanent(self):
        class FakeSMTP:
            def __init__(self, *a): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def login(self, u, p): raise smtplib.SMTPAuthenticationError(535, b"bad")
            def send_message(self, m): pass
        n = SMTPEmailNotifier("smtp.test", 587, "u", "p", "a@x.test", "b@x.test", smtp_factory=FakeSMTP)
        with self.assertRaises(PermanentError):
            n.send("s", "t")

    def test_multi_notifier_partial_failure(self):
        class Broken:
            name = "broken"
            def send(self, *a, **k): raise TransientError("down")
        with tempfile.TemporaryDirectory() as d:
            res = MultiNotifier([Broken(), OutboxNotifier(d)]).send("s", "t", html="<b>t</b>")
            self.assertEqual(res["outbox"], "ok")
            self.assertTrue(res["broken"].startswith("error"))
            with self.assertRaises(TransientError):
                MultiNotifier([Broken()]).send("s", "t")

    def test_sheets_webapp(self):
        fake = FakeHTTP().queue(200, {"ok": True, "row": 7}).queue(200, {"ok": False, "error": "bad secret"})
        store = AppsScriptSheetsStore("https://script.google.com/macros/s/X/exec", "sec", http=HttpClient(fake))
        self.assertEqual(store.append({"a": 1})["row"], 7)
        with self.assertRaises(PermanentError):
            store.append({"a": 2})
        self.assertEqual(fake.json_bodies()[0]["secret"], "sec")

    def test_csv_store(self):
        with tempfile.TemporaryDirectory() as d:
            s = CSVStore(Path(d) / "x.csv", ["a", "b"])
            s.append({"a": 1, "b": 2, "c": 3})
            self.assertEqual(s.rows(), [{"a": "1", "b": "2"}])

    def test_hubspot_upsert_create_and_update(self):
        fake = (FakeHTTP().queue(200, {"results": []}).queue(201, {"id": "101"})
                .queue(200, {"results": [{"id": "101"}]}).queue(200, {"id": "101"}))
        crm = HubSpotCRM("tok", http=HttpClient(fake))
        self.assertEqual(crm.upsert_contact({"email": "a@x.test"}), {"id": "101", "created": True})
        self.assertEqual(crm.upsert_contact({"email": "a@x.test", "phone": "1"}), {"id": "101", "created": False})
        self.assertEqual(fake.requests[3]["method"], "PATCH")
        self.assertEqual(fake.requests[0]["headers"]["Authorization"], "Bearer tok")

    def test_local_crm_merge(self):
        crm = LocalCRM()
        crm.upsert_contact({"email": "a@x.test", "name": "A"})
        crm.upsert_contact({"email": "a@x.test", "phone": "9"})
        self.assertEqual(crm.all(), [{"id": 1, "email": "a@x.test", "name": "A", "phone": "9"}])

    def test_twilio_form_and_auth(self):
        fake = FakeHTTP().queue(201, {"sid": "SM1"})
        sid = TwilioSMS("AC1", "tok", "+15550001111", http=HttpClient(fake)).send("+15550002222", "Hi")
        self.assertEqual(sid, "SM1")
        self.assertIn("To=%2B15550002222", fake.requests[0]["data"])
        self.assertTrue(fake.requests[0]["headers"]["Authorization"].startswith("Basic "))

    def test_outbox_sms(self):
        with tempfile.TemporaryDirectory() as d:
            o = OutboxSMS(d)
            o.send("+1555", "hello")
            self.assertEqual(o.messages(), [{"to": "+1555", "body": "hello"}])


class MiscTests(unittest.TestCase):
    def test_config_require(self):
        c = Config({"A": "1"})
        self.assertEqual(c.require("A"), {"A": "1"})
        with self.assertRaises(ConfigError):
            c.require("A", "B")

    def test_redact(self):
        self.assertEqual(redact({"email": "a@x", "n": {"token": "t", "ok": 1}}),
                         {"email": "[REDACTED]", "n": {"token": "[REDACTED]", "ok": 1}})

    def test_fake_clock(self):
        c = FakeClock(datetime(2026, 1, 1, tzinfo=timezone.utc))
        c.advance(hours=2)
        self.assertEqual(c.now().hour, 2)
        with self.assertRaises(ValueError):
            FakeClock(datetime(2026, 1, 1))



class KitImprovementTests(unittest.TestCase):
    def test_router_catches_exceptions_and_passes_ip(self):
        r = Router()
        seen = {}

        def ok(req):
            seen["ip"] = req["client_ip"]
            return 200, {}, None
        r.add("GET", "/ok", ok)
        r.add("GET", "/boom", lambda req: 1 / 0)
        status = []
        r({"REQUEST_METHOD": "GET", "PATH_INFO": "/ok", "REMOTE_ADDR": "10.0.0.9", "wsgi.input": io.BytesIO(b"")},
          lambda s, h: status.append(s))
        import logging
        logging.getLogger("autokit.webhook").disabled = True
        r({"REQUEST_METHOD": "GET", "PATH_INFO": "/boom", "wsgi.input": io.BytesIO(b"")}, lambda s, h: status.append(s))
        self.assertEqual(seen["ip"], "10.0.0.9")
        self.assertEqual(status, ["200 OK", "500 Internal Server Error"])

    def test_outbox_names_unique_and_configurable(self):
        with tempfile.TemporaryDirectory() as d:
            o = OutboxNotifier(d, name="email")
            for _ in range(20):
                o.send("s", "t")
            self.assertEqual(len(o.messages()), 20)
            self.assertEqual(o.name, "email")

    def test_multi_notifier_exposes_errors(self):
        class Broken:
            name = "broken"
            def send(self, *a, **k): raise PermanentError("401")
        with tempfile.TemporaryDirectory() as d:
            m = MultiNotifier([Broken(), OutboxNotifier(d)])
            m.send("s", "t")
            self.assertIsInstance(m.last_errors["broken"], PermanentError)

    def test_blank_flag_uses_default(self):
        self.assertTrue(Config({"X": ""}).flag("X", default=True))
        self.assertFalse(Config({"X": "no"}).flag("X", default=True))


class IdempotencyLockTests(unittest.TestCase):
    def test_duplicate_mark_releases_write_lock(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "idem.db")
            a, b = IdempotencyStore(path), IdempotencyStore(path)
            b.conn.execute("PRAGMA busy_timeout = 200")
            self.assertTrue(a.mark("k"))
            self.assertFalse(a.mark("k"))      # duplicate: must not leave a transaction open
            self.assertTrue(b.mark("other"))   # would raise 'database is locked' without the rollback
            a.close(); b.close()


class ServerTests(unittest.TestCase):
    def test_second_bind_on_same_port_fails(self):
        from autokit.server import create_server
        app = Router()
        first = create_server(app, "127.0.0.1", 0)
        port = first.server_address[1]
        try:
            with self.assertRaises(OSError):
                create_server(app, "127.0.0.1", port)
        finally:
            first.server_close()


class FormulaInjectionTests(unittest.TestCase):
    def test_csv_and_sheets_neutralise_formulas(self):
        from autokit.adapters.sheets import safe_cell
        self.assertEqual(safe_cell('=HYPERLINK("http://x.test","hi")'), '\'=HYPERLINK("http://x.test","hi")')
        self.assertEqual(safe_cell("+1 555 0100"), "'+1 555 0100")
        self.assertEqual(safe_cell("Jane"), "Jane")
        self.assertEqual(safe_cell(-5), -5)
        with tempfile.TemporaryDirectory() as d:
            s = CSVStore(Path(d) / "x.csv", ["name"])
            s.append({"name": "=1+1"})
            self.assertEqual(s.rows(), [{"name": "'=1+1"}])
        fake = FakeHTTP().queue(200, {"ok": True})
        AppsScriptSheetsStore("https://script.google.com/macros/s/X/exec", "s", http=HttpClient(fake)).append({"n": "@SUM(A1)"})
        self.assertEqual(fake.json_bodies()[0]["row"]["n"], "'@SUM(A1)")


class DeadLetterConcurrencyTests(unittest.TestCase):
    def test_items_pushed_during_replay_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            dlq = DeadLetterQueue(Path(d) / "dlq.jsonl")
            dlq.push({"n": 1}, PermanentError("x"))
            other = DeadLetterQueue(Path(d) / "dlq.jsonl")
            ok, left = dlq.replay(lambda p: other.push({"n": 2}, PermanentError("new during replay")))
            self.assertEqual((ok, left), (1, 1))
            self.assertEqual([e["payload"] for e in dlq.items()], [{"n": 2}])


if __name__ == "__main__":
    unittest.main()
