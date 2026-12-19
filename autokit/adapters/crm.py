"""CRM adapters: HubSpot (private-app token) and a local SQLite CRM for development and tests."""
import json
import sqlite3
from datetime import datetime, timezone

from ..http import HttpClient

HUBSPOT = "https://api.hubapi.com"


class HubSpotCRM:
    """Upsert contacts by email via HubSpot CRM v3. Token = a HubSpot private app token
    with crm.objects.contacts.read/write scopes."""

    def __init__(self, token, http=None, base_url=HUBSPOT):
        self.headers = {"Authorization": f"Bearer {token}"}
        self.http = http or HttpClient()
        self.base = base_url

    def find_by_email(self, email):
        body = {"filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}],
                "properties": ["email"], "limit": 1}
        res = self.http.post_json(f"{self.base}/crm/v3/objects/contacts/search", body, self.headers).json() or {}
        results = res.get("results") or []
        return results[0]["id"] if results else None

    def upsert_contact(self, properties: dict):
        existing = self.find_by_email(properties["email"])
        if existing:
            self.http.request("PATCH", f"{self.base}/crm/v3/objects/contacts/{existing}",
                              json_body={"properties": properties}, headers=self.headers)
            return {"id": existing, "created": False}
        res = self.http.post_json(f"{self.base}/crm/v3/objects/contacts", {"properties": properties}, self.headers)
        return {"id": (res.json() or {}).get("id"), "created": True}


class LocalCRM:
    def __init__(self, path=":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")  # avoids an fsync per commit (very slow on Windows)
        self.conn.execute("CREATE TABLE IF NOT EXISTS contacts (id INTEGER PRIMARY KEY, email TEXT UNIQUE, "
                          "properties TEXT, created_at TEXT, updated_at TEXT)")
        self.conn.commit()

    def upsert_contact(self, properties: dict):
        now = datetime.now(timezone.utc).isoformat()
        row = self.conn.execute("SELECT id, properties FROM contacts WHERE email = ?", (properties["email"],)).fetchone()
        if row:
            merged = {**json.loads(row[1]), **properties}
            self.conn.execute("UPDATE contacts SET properties = ?, updated_at = ? WHERE id = ?",
                              (json.dumps(merged), now, row[0]))
            self.conn.commit()
            return {"id": row[0], "created": False}
        cur = self.conn.execute("INSERT INTO contacts (email, properties, created_at, updated_at) VALUES (?, ?, ?, ?)",
                                (properties["email"], json.dumps(properties), now, now))
        self.conn.commit()
        return {"id": cur.lastrowid, "created": True}

    def all(self):
        return [{"id": r[0], **json.loads(r[1])} for r in self.conn.execute("SELECT id, properties FROM contacts ORDER BY id")]

    def close(self):
        self.conn.close()
