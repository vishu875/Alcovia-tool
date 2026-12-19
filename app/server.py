"""Thin HTTP layer using only the standard library: no install step."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import tools
from .errors import ToolError
from .store import Store


def handle_tool(store, name, body):
    """Pure function, so tests can call it without a socket."""
    try:
        if not isinstance(body, dict):
            raise ToolError("invalid_request", "Body must be a JSON object.")
        with store.lock:
            data = tools.call(store, name, body.get("caller_id"), body.get("role"), body.get("args", {}))
        return {"ok": True, "data": data}
    except ToolError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}
    except Exception:  # never leak internals or a half-applied state to the model
        return {"ok": False, "error": {"code": "invalid_request", "message": "The request could not be processed."}}


def make_handler(store):
    class H(BaseHTTPRequestHandler):
        def _send(self, status, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            return json.loads(raw) if raw.strip() else {}

        def do_GET(self):
            if self.path.rstrip("/") == "/tools":
                return self._send(200, {"tools": tools.describe()})
            self._send(404, {"ok": False, "error": {"code": "not_found", "message": "Unknown path."}})

        def do_POST(self):
            path = self.path.split("?")[0].rstrip("/")
            try:
                body = self._body()
            except (ValueError, UnicodeDecodeError):
                return self._send(200, {"ok": False, "error": {"code": "invalid_request", "message": "Body is not valid JSON."}})
            if path == "/reset":
                with store.lock:
                    store.reset()
                return self._send(200, {"ok": True, "data": {"reset": True}})
            if path.startswith("/tools/"):
                return self._send(200, handle_tool(store, path[len("/tools/"):], body))
            self._send(404, {"ok": False, "error": {"code": "not_found", "message": "Unknown path."}})

        def log_message(self, *a):
            pass
    return H


def serve(data_dir, log_path, port):
    store = Store(data_dir, log_path)
    for issue in store.issues:
        print("data issue:", issue)
    print(f"Alcovia tools on http://0.0.0.0:{port}  (now = {store.now.isoformat()})")
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(store)).serve_forever()
