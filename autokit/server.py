"""Development/production WSGI serving with an EXCLUSIVE port bind.

wsgiref's default server sets SO_REUSEADDR, which on Windows lets a second process silently bind the same
port (requests then go to whichever server the OS picks). This happened during development.
"""
import socket
import sys
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server


class ExclusiveWSGIServer(WSGIServer):
    allow_reuse_address = False

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):  # structured app logs are the source of truth
        pass


def create_server(app, host="127.0.0.1", port=8000):
    """Return a bound server; raises OSError with a clear message if the port is taken."""
    try:
        return make_server(host, port, app, server_class=ExclusiveWSGIServer, handler_class=QuietHandler)
    except OSError as exc:
        raise OSError(f"Port {port} on {host} is already in use or not permitted ({exc}). "
                      f"Stop the other process or pass a different --port.") from exc


def serve(app, host="127.0.0.1", port=8000):
    httpd = create_server(app, host, port)
    print(f"Serving on http://{host}:{port}  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
