"""Notification adapters: Slack incoming webhook, SMTP email, local outbox (development), and fan-out."""
import json
import smtplib
import uuid
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

from ..errors import PermanentError, TransientError
from ..http import HttpClient


class SlackWebhookNotifier:
    """Posts to a Slack incoming webhook URL created in the account owner's Slack workspace."""

    name = "slack"

    def __init__(self, webhook_url, http=None):
        if not webhook_url.startswith("https://hooks.slack.com/"):
            raise PermanentError("Slack webhook URL must start with https://hooks.slack.com/")
        self.url = webhook_url
        self.http = http or HttpClient()

    def send(self, subject, text, html=None, to=None):
        self.http.post_json(self.url, {"text": f"*{subject}*\n{text}"})


class SMTPEmailNotifier:
    """Sends email through an SMTP provider (Google Workspace, Microsoft 365, SendGrid, etc.)."""

    name = "email"

    def __init__(self, host, port, username, password, sender, default_to, use_ssl=False, smtp_factory=None):
        self.host, self.port, self.username, self.password = host, int(port), username, password
        self.sender, self.default_to, self.use_ssl = sender, default_to, use_ssl
        self.smtp_factory = smtp_factory  # injectable for tests

    def _connect(self):
        if self.smtp_factory:
            return self.smtp_factory(self.host, self.port)
        if self.use_ssl:
            return smtplib.SMTP_SSL(self.host, self.port, context=ssl.create_default_context(), timeout=20)
        conn = smtplib.SMTP(self.host, self.port, timeout=20)
        conn.starttls(context=ssl.create_default_context())
        return conn

    def send(self, subject, text, html=None, to=None):
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, self.sender, to or self.default_to
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype="html")
        try:
            with self._connect() as conn:
                if self.username:
                    conn.login(self.username, self.password)
                conn.send_message(msg)
        except smtplib.SMTPAuthenticationError as exc:
            raise PermanentError(f"SMTP authentication failed: {exc}") from exc
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, OSError) as exc:
            raise TransientError(f"SMTP connection problem: {exc}") from exc


class OutboxNotifier:
    """Development notifier: writes each message to a timestamped file instead of sending it."""

    name = "outbox"

    def __init__(self, directory, name="outbox"):
        self.name = name
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def send(self, subject, text, html=None, to=None):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f") + "-" + uuid.uuid4().hex[:8]
        record = {"at": stamp, "to": to, "subject": subject, "text": text}
        (self.dir / f"{stamp}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        if html:
            (self.dir / f"{stamp}.html").write_text(html, encoding="utf-8")
        return stamp

    def messages(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.dir.glob("*.json"))]


class MultiNotifier:
    """Sends to every channel; one failing channel does not block the others.

    Returns {channel: "ok" | "error: ..."}; raises only if ALL channels failed.
    """

    def __init__(self, notifiers):
        self.notifiers = notifiers
        self.last_errors = {}  # {channel: exception} from the most recent send, for per-channel retry/DLQ

    def send(self, subject, text, html=None, to=None):
        results = {}
        self.last_errors = {}
        for n in self.notifiers:
            try:
                n.send(subject, text, html=html, to=to)
                results[getattr(n, "name", type(n).__name__)] = "ok"
            except Exception as exc:  # noqa: BLE001
                results[getattr(n, "name", type(n).__name__)] = f"error: {exc}"
                self.last_errors[getattr(n, "name", type(n).__name__)] = exc
        if results and all(v != "ok" for v in results.values()):
            raise TransientError(f"All notification channels failed: {results}")
        return results
