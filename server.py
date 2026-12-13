"""Gig Dice Tracker server - Python standard library only.

  GET  /            start page with links
  GET  /overlay     OBS browser source (view only)
  GET  /control     control panel (phone / second monitor)
  GET  /events      Server-Sent Events stream of the game state
  GET  /state       current state as JSON
  POST /action      {"type": ..., ...}  -> apply an action

Environment variables:
  PORT          (default 8080)
  HOST          (default 0.0.0.0)
  CONTROL_KEY   if set, POST /action needs header "X-Control-Key: <key>"
                (open the control panel once as /control?key=<key>)
  STATE_FILE    where the game is saved (default ./data/state.json)
"""
import copy
import hmac
import json
import mimetypes
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import game

ROOT = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(ROOT, "public")
PORT = int(os.environ.get("PORT", "8080"))
HOST = os.environ.get("HOST", "0.0.0.0")
CONTROL_KEY = os.environ.get("CONTROL_KEY", "")
STATE_FILE = os.environ.get("STATE_FILE", os.path.join(ROOT, "data", "state.json"))
HISTORY_LIMIT = 200
PAGES = {"/": "index.html", "/overlay": "overlay.html", "/control": "control.html"}


class Store:
    def __init__(self):
        self.cond = threading.Condition()
        self.history = []
        self.version = 0
        self.state = self._load() or game.new_game()

    def _load(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                state = json.load(f)
            return state if "dice" in state else None
        except (OSError, ValueError):
            return None

    def _save(self):
        try:
            os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f)
            os.replace(tmp, STATE_FILE)
        except OSError as e:
            print("Could not save state:", e)

    def snapshot(self):
        with self.cond:
            return self._payload()

    def _payload(self):
        return {"version": self.version, "canUndo": bool(self.history), "state": self.state}

    def apply(self, action):
        with self.cond:
            kind = action.get("type")
            if kind == "undo":
                if not self.history:
                    raise game.GameError("Nothing to undo.")
                self.state = self.history.pop()
                self.state["event"] = {"n": self.state["event"]["n"] + 1000, "type": "undo", "dice": []}
            else:
                before = copy.deepcopy(self.state)
                try:
                    if kind == "newGame":
                        names = {k: v["name"] for k, v in self.state["players"].items()}
                        self.state = game.new_game(names)
                        self.state["event"]["n"] = before["event"]["n"] + 1
                    else:
                        game.apply(self.state, action)
                except Exception:
                    self.state = before
                    raise
                self.history.append(before)
                del self.history[:-HISTORY_LIMIT]
            self.version += 1
            self._save()
            self.cond.notify_all()
            return self._payload()

    def wait(self, seen, timeout):
        with self.cond:
            self.cond.wait_for(lambda: self.version != seen, timeout)
            return self._payload() if self.version != seen else None


STORE = Store()


class Handler(BaseHTTPRequestHandler):
    server_version = "GigDiceTracker/1"

    def log_message(self, fmt, *args):  # keep the console quiet except for errors
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj))

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/events":
            return self._events()
        if path == "/state":
            return self._json(200, STORE.snapshot())
        if path == "/health":
            return self._send(200, "ok", "text/plain")
        name = PAGES.get(path) or (path[len("/static/"):] if path.startswith("/static/") else None)
        if name:
            return self._file(name)
        self._send(404, "Not found", "text/plain")

    def _file(self, name):
        full = os.path.realpath(os.path.join(PUBLIC, name))
        if not full.startswith(os.path.realpath(PUBLIC) + os.sep) or not os.path.isfile(full):
            return self._send(404, "Not found", "text/plain")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            self._send(200, f.read(), ctype)

    def _events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")  # don't let nginx buffer the stream
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        payload = STORE.snapshot()
        try:
            while True:
                if payload is None:
                    self.wfile.write(b": ping\n\n")
                else:
                    self.wfile.write(b"data: " + json.dumps(payload).encode("utf-8") + b"\n\n")
                    seen = payload["version"]
                self.wfile.flush()
                payload = STORE.wait(seen, 15)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    def do_POST(self):
        if urlparse(self.path).path != "/action":
            return self._send(404, "Not found", "text/plain")
        if CONTROL_KEY and not hmac.compare_digest(self.headers.get("X-Control-Key", ""), CONTROL_KEY):
            return self._json(403, {"error": "Wrong or missing control key."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            action = json.loads(self.rfile.read(min(length, 65536)) or b"{}")
            if not isinstance(action, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "Invalid JSON."})
        try:
            self._json(200, STORE.apply(action))
        except game.GameError as e:
            self._json(409, {"error": str(e)})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # Browsers/OBS drop connections all the time (page reloads, SSE reconnects) - not worth a traceback.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class DualStackServer(Server):
    """Listens on IPv6 and IPv4 at once, so "localhost" (::1 on Windows) connects instantly."""
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def make_server():
    if HOST in ("0.0.0.0", "::", ""):
        try:
            return DualStackServer(("::", PORT), Handler)
        except (OSError, AttributeError, ValueError):
            pass  # no IPv6 on this machine - fall back to IPv4 only
    return Server((HOST, PORT), Handler)


def main():
    server = make_server()
    print("Gig Dice Tracker running on http://%s:%d" % ("localhost" if HOST == "0.0.0.0" else HOST, PORT))
    print("  Overlay (OBS browser source): /overlay   Control panel: /control")
    print("  Control key: %s" % ("set" if CONTROL_KEY else "none (anyone with the URL can control)"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
