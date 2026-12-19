"""SMS adapters: Twilio and a local outbox for development."""
import base64
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..http import HttpClient


class TwilioSMS:
    def __init__(self, account_sid, auth_token, from_number, http=None):
        self.url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
        cred = base64.b64encode(f"{account_sid}:{auth_token}".encode()).decode()
        self.headers = {"Authorization": f"Basic {cred}"}
        self.from_number = from_number
        self.http = http or HttpClient()

    def send(self, to, body):
        res = self.http.request("POST", self.url, form={"To": to, "From": self.from_number, "Body": body},
                                headers=self.headers)
        return (res.json() or {}).get("sid")


class OutboxSMS:
    def __init__(self, directory):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def send(self, to, body):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f") + "-" + uuid.uuid4().hex[:8]
        (self.dir / f"sms-{stamp}.json").write_text(json.dumps({"to": to, "body": body}), encoding="utf-8")
        return stamp

    def messages(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.dir.glob("sms-*.json"))]
