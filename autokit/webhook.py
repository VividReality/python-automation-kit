"""Webhook security helpers and a tiny WSGI router (deployable on any WSGI host)."""
import hashlib
import hmac
import json


def sign(secret, body):
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def verify_signature(secret, body, signature):
    """Constant-time check of an HMAC-SHA256 hex signature (header value may be prefixed 'sha256=')."""
    if not signature:
        return False
    signature = signature.split("=", 1)[-1] if signature.startswith("sha256=") else signature
    return hmac.compare_digest(sign(secret, body), signature)


class Router:
    """Minimal WSGI app: router.add('POST', '/path', handler(request) -> (status, body, headers))."""

    MAX_BODY = 1_000_000

    def __init__(self):
        self.routes = {}

    def add(self, method, path, handler):
        self.routes[(method.upper(), path)] = handler

    def __call__(self, environ, start_response):
        method, path = environ["REQUEST_METHOD"], environ.get("PATH_INFO", "/")
        handler = self.routes.get((method, path))
        if handler is None:
            return self._send(start_response, 404, {"error": "not found"})
        try:
            length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > self.MAX_BODY:
            return self._send(start_response, 413, {"error": "payload too large"})
        body = environ["wsgi.input"].read(length) if length else b""
        request = {"method": method, "path": path, "body": body,
                   "headers": {k[5:].replace("_", "-").lower(): v for k, v in environ.items() if k.startswith("HTTP_")},
                   "content_type": environ.get("CONTENT_TYPE", ""), "query": environ.get("QUERY_STRING", ""),
                   "client_ip": environ.get("REMOTE_ADDR", "")}
        try:
            status, payload, headers = handler(request)
        except Exception:  # noqa: BLE001 - never leak a traceback to the caller
            import logging
            logging.getLogger("autokit.webhook").exception("Unhandled error in %s %s", method, path)
            return self._send(start_response, 500, {"error": "internal error"})
        return self._send(start_response, status, payload, headers)

    @staticmethod
    def _send(start_response, status, payload, headers=None):
        reasons = {200: "OK", 201: "Created", 202: "Accepted", 400: "Bad Request", 401: "Unauthorized",
                   403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 429: "Too Many Requests", 409: "Conflict", 413: "Payload Too Large", 422: "Unprocessable Entity",
                   500: "Internal Server Error", 503: "Service Unavailable"}
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload).encode("utf-8")
            ctype = "application/json"
        else:
            data = payload.encode("utf-8") if isinstance(payload, str) else payload
            ctype = "text/html; charset=utf-8"
        hdrs = [("Content-Type", ctype), ("Content-Length", str(len(data)))] + list((headers or {}).items())
        start_response(f"{status} {reasons.get(status, '')}", hdrs)
        return [data]
