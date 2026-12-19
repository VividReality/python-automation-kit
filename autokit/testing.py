"""Test doubles: a scripted fake HTTP transport that records every request."""
import json

from .http import Response


class FakeHTTP:
    def __init__(self, responses=None):
        self.responses = list(responses or [])   # Response objects or Exceptions, consumed in order
        self.requests = []

    def queue(self, status=200, body="", headers=None):
        self.responses.append(Response(status, body if isinstance(body, str) else json.dumps(body), headers))
        return self

    def queue_error(self, exc):
        self.responses.append(exc)
        return self

    def __call__(self, method, url, headers, data, timeout):
        self.requests.append({"method": method, "url": url, "headers": headers,
                              "data": data.decode("utf-8") if data else None})
        if not self.responses:
            return Response(200, "{}")
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def json_bodies(self):
        return [json.loads(r["data"]) for r in self.requests if r["data"] and r["data"].startswith(("{", "["))]
