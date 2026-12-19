"""Spreadsheet adapters.

AppsScriptSheetsStore posts rows to a Google Apps Script web app that the spreadsheet owner deploys inside
their own Google account (templates/apps_script_sheets_webapp.gs). No service-account keys leave
that account.
"""
import csv
from pathlib import Path

from ..errors import PermanentError
from ..http import HttpClient


FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value):
    """Neutralise spreadsheet formula injection (CSV/Sheets): text starting with = + - @ TAB CR gets a leading
    apostrophe so it is stored as text. Numbers (int/float) pass through unchanged."""
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def safe_row(row: dict):
    return {k: safe_cell(v) for k, v in row.items()}


class AppsScriptSheetsStore:
    def __init__(self, webapp_url, shared_secret, sheet="Leads", http=None):
        if not webapp_url.startswith("https://script.google.com/"):
            raise PermanentError("Apps Script web app URL must start with https://script.google.com/")
        self.url, self.secret, self.sheet = webapp_url, shared_secret, sheet
        self.http = http or HttpClient()

    def append(self, row: dict):
        resp = self.http.post_json(self.url, {"secret": self.secret, "sheet": self.sheet, "row": safe_row(row)})
        result = resp.json() or {}
        if not result.get("ok"):
            raise PermanentError(f"Sheets web app rejected the row: {result.get('error', 'unknown error')}")
        return result


class CSVStore:
    """Local development store with the same interface."""

    def __init__(self, path, fieldnames):
        self.path, self.fieldnames = Path(path), list(fieldnames)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, row: dict):
        new = not self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=self.fieldnames, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerow(safe_row(row))
        return {"ok": True}

    def rows(self):
        if not self.path.exists():
            return []
        with self.path.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
