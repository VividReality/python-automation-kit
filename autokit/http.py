"""Minimal JSON-over-HTTPS client on urllib, mapping failures to the error taxonomy.

The transport is injectable, so tests never touch the network (see autokit.testing.FakeHTTP).
"""
import json
import urllib.error
import urllib.request

from .errors import PermanentError, TransientError

RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class Response:
    def __init__(self, status, body, headers=None):
        self.status = status
        self.body = body
        self.headers = headers or {}

    def json(self):
        return json.loads(self.body) if self.body else None


def urllib_transport(method, url, headers, data, timeout):
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return Response(resp.status, resp.read().decode("utf-8"), dict(resp.headers))
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {}))
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise TransientError(f"Network error calling {url}: {exc}") from exc


class HttpClient:
    def __init__(self, transport=urllib_transport, timeout=15):
        self.transport = transport
        self.timeout = timeout

    def request(self, method, url, json_body=None, headers=None, form=None):
        headers = dict(headers or {})
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        elif form is not None:
            from urllib.parse import urlencode
            data = urlencode(form).encode("utf-8")
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
        resp = self.transport(method, url, headers, data, self.timeout)
        if resp.status in RETRYABLE_STATUS:
            raise TransientError(f"{method} {url} -> HTTP {resp.status}")
        if resp.status >= 400:
            raise PermanentError(f"{method} {url} -> HTTP {resp.status}: {resp.body[:300]}")
        return resp

    def post_json(self, url, body, headers=None):
        return self.request("POST", url, json_body=body, headers=headers)

    def get_json(self, url, headers=None):
        return self.request("GET", url, headers=headers).json()
