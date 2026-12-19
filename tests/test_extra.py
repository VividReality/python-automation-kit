"""Tests added when the kit was published: logging output, webhook rejection paths, retry hooks, scaffolder."""
import io
import json
import logging
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from autokit.errors import TransientError
from autokit.log import get_logger, redact
from autokit.retry import retry
from autokit.webhook import Router, sign, verify_signature

ROOT = Path(__file__).resolve().parent.parent


class LogRedactionTests(unittest.TestCase):
    def test_json_log_line_redacts_nested_and_case_insensitive_keys(self):
        stream = io.StringIO()
        log = get_logger("autokit.test.redaction", stream=stream)
        log.info("lead received", extra={"data": {"Email": "a@x.test", "items": [{"api_key": "k1", "sku": "A1"}]}})
        line = json.loads(stream.getvalue().strip())
        self.assertEqual(line["msg"], "lead received")
        self.assertEqual(line["data"]["Email"], "[REDACTED]")
        self.assertEqual(line["data"]["items"], [{"api_key": "[REDACTED]", "sku": "A1"}])
        self.assertNotIn("a@x.test", stream.getvalue())

    def test_redact_leaves_input_unchanged(self):
        original = {"token": "t", "n": 1}
        redact(original)
        self.assertEqual(original, {"token": "t", "n": 1})


class WebhookRejectionTests(unittest.TestCase):
    def test_tampered_body_and_wrong_prefix_are_rejected(self):
        body = b'{"order": 1, "total": 10}'
        good = sign("s3cret", body)
        self.assertFalse(verify_signature("s3cret", b'{"order": 1, "total": 99}', good))
        self.assertFalse(verify_signature("s3cret", body, ""))
        self.assertFalse(verify_signature("s3cret", body, "sha1=" + good))

    def test_oversized_body_is_rejected_before_handler_runs(self):
        called = []
        r = Router()
        r.add("POST", "/hook", lambda req: called.append(1) or (200, {}, None))
        status = []
        env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/hook",
               "CONTENT_LENGTH": str(Router.MAX_BODY + 1), "wsgi.input": io.BytesIO(b"")}
        r(env, lambda s, h: status.append(s))
        self.assertEqual(status, ["413 Payload Too Large"])
        self.assertEqual(called, [])


class RetryHookTests(unittest.TestCase):
    def test_on_retry_reports_attempt_and_capped_delay(self):
        events = []

        @retry(max_attempts=4, base_delay=1.0, max_delay=2.0, sleep=lambda s: None, rng=lambda: 1.0,
               on_retry=lambda attempt, exc, delay: events.append((attempt, delay)))
        def always():
            raise TransientError("down")
        with self.assertRaises(TransientError):
            always()
        self.assertEqual(events, [(1, 1.0), (2, 2.0), (3, 2.0)])  # 1, 2, then capped at max_delay


class ScaffolderTests(unittest.TestCase):
    def test_new_project_vendors_kit_and_fills_placeholders(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "lead-flow"
            subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "new_project.py"), str(dest),
                            "--name", "Lead Flow", "--package", "leadflow"],
                           check=True, capture_output=True, text=True)
            self.assertTrue((dest / "autokit" / "retry.py").exists())
            self.assertTrue((dest / "leadflow" / "__init__.py").exists())
            readme = (dest / "README.md").read_text(encoding="utf-8")
            self.assertIn("# Lead Flow", readme)
            self.assertNotIn("{{", readme + (dest / "DEPLOYMENT.md").read_text(encoding="utf-8"))
            self.assertTrue((dest / "deploy" / "leadflow.service").exists())

    def test_new_project_rejects_bad_package_name(self):
        with tempfile.TemporaryDirectory() as d:
            res = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "new_project.py"), str(Path(d) / "x"),
                                  "--name", "X", "--package", "Bad-Name"], capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)


class ExampleTests(unittest.TestCase):
    def test_webhook_demo_runs_offline_and_reaches_expected_outcomes(self):
        res = subprocess.run([sys.executable, "-B", str(ROOT / "examples" / "webhook_demo.py")],
                             check=True, capture_output=True, text=True)
        out = res.stdout
        for expected in ("200 OK  {\"status\": \"processed\"}", "200 OK  {\"status\": \"duplicate\"}",
                         "401 Unauthorized", "422 Unprocessable Entity", "202 Accepted",
                         "1 succeeded, 0 still failing", "5 downstream requests"):
            self.assertIn(expected, out)
        self.assertNotIn("buyer@example.com", out)


if __name__ == "__main__":
    logging.basicConfig()
    unittest.main()
