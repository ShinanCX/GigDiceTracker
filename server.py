"""Gig Dice Tracker server - Python standard library only.

  GET  /            start page with links
  GET  /overlay     OBS browser source (view only)
  GET  /control     control panel (phone / second monitor)
  GET  /events      Server-Sent Events stream of the game state
  GET  /state       current state as JSON
  POST /action      {"type": ..., ...}  -> apply an action (header X-Control-Key decides the role)
  GET  /api/whoami  role of the given key: host / p1 / p2 / null
  GET  /api/links   player keys of the current match (host only)

Environment variables:
  PORT          (default 8080)
  HOST          (default 0.0.0.0; "localhost" = this PC only, IPv4 and IPv6)
  CONTROL_KEY   if set, POST /action needs header "X-Control-Key: <key>"
                (open the control panel once as /control?key=<key>)
  STATE_FILE    where the game is saved (default ./data/state.json)
"""
import copy
import errno
import hashlib
import hmac
import json
import mimetypes
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import game

# Inside the Windows .exe (PyInstaller) the pages are unpacked to sys._MEIPASS.
ROOT = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(ROOT, "public")
PORT = int(os.environ.get("PORT", "8080"))
HOST = os.environ.get("HOST", "0.0.0.0")
CONTROL_KEY = os.environ.get("CONTROL_KEY", "")
STATE_FILE = os.environ.get("STATE_FILE", os.path.join(ROOT, "data", "state.json"))
HISTORY_LIMIT = 200
PAGES = {"/": "index.html", "/overlay": "overlay.html", "/control": "control.html"}


# Time for the whole match by stage and format (Tournament Rules 3.4.5)
MATCH_SECONDS = {("swiss", 1): 30 * 60, ("swiss", 3): 50 * 60,
                 ("knockout", 1): 55 * 60, ("knockout", 3): 75 * 60}
SIDEBOARD_SECONDS = 3 * 60                  # sideboarding: Bo1 before the match, Bo3 between games


def new_timer(match_id):
    return {"matchId": match_id, "duration": None, "started": False, "running": False,
            "runningSince": None, "elapsed": 0.0, "expired": False}


class Store:
    """Game state + undo history + the match clock.

    The clock lives outside the undoable game state: undo never turns back time, and pausing isn't undone.
    It starts when game 1 begins, runs across all games of the match and stops when the match is over."""

    def __init__(self):
        self.cond = threading.Condition()
        self.history = []   # (state, timer, actor role) snapshots
        self.version = 0
        self.state, self.timer = self._load()
        # sideboard timer (information only): {"key": which sideboarding phase, "endsAt": epoch, "active": bool}
        self.sideboard = {"key": None, "endsAt": None, "active": False, "stopped": False}
        self._sync_timer()
        threading.Thread(target=self._clock, daemon=True).start()

    # ---- persistence
    def _load(self):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                saved = json.load(f)
            state, timer = saved.get("state"), saved.get("timer")
            if state and "dice" in state and "match" in state and "id" in state["match"] and timer:
                if timer["running"]:  # the server was down: don't count that time
                    timer["runningSince"] = time.time()
                return state, timer
        except (OSError, ValueError, AttributeError):
            pass
        state = game.new_game()  # no save, or one from an older version: start fresh
        return state, new_timer(state["match"]["id"])

    def _save(self):
        try:
            os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"state": self.state, "timer": self.timer}, f)
            os.replace(tmp, STATE_FILE)
        except OSError as e:
            print("Could not save state:", e)

    # ---- clock
    def _used(self):
        t = self.timer
        return t["elapsed"] + (time.time() - t["runningSince"] if t["running"] else 0)

    def _stop(self):
        t = self.timer
        if t["running"]:
            t["elapsed"] = self._used()
            t["running"] = False

    def _sync_timer(self):
        """Keep the clock in step with the game after every change."""
        m, t = self.state["match"], self.timer
        if t["matchId"] != m["id"] or (m["game"] == 1 and self.state["first"] is None and not m.get("final")):
            self.timer = t = new_timer(m["id"])   # new match, or back in game-1 setup: clock not started
        if not t["started"] and self.state["first"] is not None and m["format"] and not m.get("untimed"):
            t.update(duration=MATCH_SECONDS[(m.get("stage", "swiss"), m["format"])], started=True, running=True, runningSince=time.time())
        if t["expired"] and not self.state.get("timeUp") and not game.match_over(self.state):
            game.time_up(self.state)   # e.g. an undo went back to before time was called
        if game.match_over(self.state):
            self._stop()   # freeze the clock at the end of the match
        self._sync_sideboard()

    def _sideboard_phase(self):
        """Key of the current sideboarding phase, or None.
        Bo1: before the match (until the first player is chosen). Bo3: after a game, until "next game"."""
        st, m = self.state, self.state["match"]
        if m.get("final") or game.match_over(st):
            return None
        if m["format"] == 1 and m["game"] == 1 and st["first"] is None:
            return "%s:pre" % m["id"]
        if m["format"] == 3 and game.game_over(st):
            return "%s:after%d" % (m["id"], m["game"])
        return None

    def _sync_sideboard(self):
        sb, key = self.sideboard, self._sideboard_phase()
        if key is None:
            sb["active"] = False
        elif key != sb["key"]:   # a new sideboarding phase: start 3 minutes
            sb.update(key=key, endsAt=time.time() + SIDEBOARD_SECONDS, active=True, stopped=False)
        else:                    # same phase again (e.g. undo of "next game"): original end time, unless stopped by hand
            sb["active"] = not sb.get("stopped")

    def _clock(self):
        while True:
            time.sleep(0.25)
            with self.cond:
                t = self.timer
                if t["running"] and t["duration"] and self._used() >= t["duration"]:
                    t.update(elapsed=float(t["duration"]), running=False, expired=True)
                    if not game.match_over(self.state):
                        game.time_up(self.state)
                    self._sync_timer()
                    self._changed()

    def _who(self, role):
        p = game.role_player(role)
        return game._name(self.state, p) if p else "host"

    def _toggle_pause(self, role="host"):
        t = self.timer
        if self.state["match"].get("untimed"):
            raise game.GameError("This match is untimed.")
        if not t["started"]:
            raise game.GameError("The match timer starts when game 1 begins.")
        if t["expired"] or game.match_over(self.state):
            raise game.GameError("The match timer has already ended.")
        if t["running"]:
            self._stop()
            game._log(self.state, "Timer paused (%s)." % self._who(role))
        else:
            t.update(running=True, runningSince=time.time())
            game._log(self.state, "Timer resumed (%s)." % self._who(role))

    # ---- api
    def snapshot(self):
        with self.cond:
            return self._payload()

    def _payload(self):
        t = self.timer
        timer = {"duration": t["duration"], "started": t["started"], "running": t["running"], "expired": t["expired"],
                 "remaining": max(0.0, t["duration"] - self._used()) if t["duration"] else None}
        sb = self.sideboard
        sideboard = {"remaining": max(0.0, sb["endsAt"] - time.time())} if sb["active"] else None
        return {"version": self.version, "canUndo": bool(self.history), "state": self.state,
                "lastActor": self.history[-1][2] if self.history else None,   # who made the undoable action
                "timer": timer, "sideboard": sideboard}

    def _changed(self):
        self.version += 1
        self._save()
        self.cond.notify_all()

    def apply(self, action, role="host"):
        """role: "host" (full control), "p1" or "p2" (player links: own side only)."""
        with self.cond:
            kind = action.get("type")
            if kind == "toggleTimer":          # host and both players
                self._toggle_pause(role)
            elif kind == "stopSideboard":      # host and both players
                if not self.sideboard["active"]:
                    raise game.GameError("No sideboard timer is running.")
                self.sideboard.update(active=False, stopped=True)
            elif kind == "undo":
                if not self.history:
                    raise game.GameError("Nothing to undo.")
                if role != "host" and self.history[-1][2] != role:
                    raise game.GameError("You can only undo your own last action - ask the host for anything else.")
                state, timer, _actor = self.history.pop()
                if state["match"]["id"] != self.state["match"]["id"]:
                    self.timer = timer   # undoing a "new match": bring that match's clock back too
                self.state = state
                self.state["event"] = {"n": self.state["event"]["n"] + 1000, "type": "undo", "dice": []}
            else:
                game.check_permission(self.state, action, role)
                before = (copy.deepcopy(self.state), copy.deepcopy(self.timer), role)
                try:
                    game.apply(self.state, action)
                except Exception:
                    self.state = before[0]
                    raise
                self.history.append(before)
                del self.history[:-HISTORY_LIMIT]
            self._sync_timer()
            self._changed()
            return self._payload()

    def wait(self, seen, timeout):
        with self.cond:
            self.cond.wait_for(lambda: self.version != seen, timeout)
            return self._payload() if self.version != seen else None


STORE = Store()

# Without a CONTROL_KEY (local use) everyone is host; player links still work, signed with a per-run secret.
_SECRET = (CONTROL_KEY or os.urandom(16).hex()).encode()


def link_id(state=None):
    """What the player links follow: kept by a rematch, new with every New match (older saves: the match id)."""
    m = (state or STORE.state)["match"]
    return m.get("linkId") or m["id"]


def player_key(match_id, p):
    """Player p's key for one link id. New match -> new keys, so old player links stop working.
    Derived from the control key, so nothing secret is stored in the (public) game state."""
    return hmac.new(_SECRET, ("%s:player%d" % (match_id, p)).encode(), hashlib.sha256).hexdigest()[:24]


def role_for(key):
    """"host", "p1", "p2", or None (no access)."""
    if CONTROL_KEY and key and hmac.compare_digest(key, CONTROL_KEY):
        return "host"
    match_id = link_id()
    for p in (1, 2):
        if key and hmac.compare_digest(key, player_key(match_id, p)):
            return "p%d" % p
    return None if CONTROL_KEY else "host"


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
        if path == "/api/whoami":   # which role does this key have?
            role = role_for(self.headers.get("X-Control-Key", ""))
            return self._json(200, {"role": role, "matchId": STORE.state["match"]["id"]})
        if path == "/api/links":    # player keys of the current match (host only)
            if role_for(self.headers.get("X-Control-Key", "")) != "host":
                return self._json(403, {"error": "Only the host can see the player links."})
            mid = link_id()
            return self._json(200, {"1": player_key(mid, 1), "2": player_key(mid, 2)})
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
        role = role_for(self.headers.get("X-Control-Key", ""))
        if not role:
            return self._json(403, {"error": "Wrong or expired key - ask the host for a current link."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            action = json.loads(self.rfile.read(min(length, 65536)) or b"{}")
            if not isinstance(action, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "Invalid JSON."})
        try:
            self._json(200, STORE.apply(action, role))
        except game.GameError as e:
            self._json(409, {"error": str(e)})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second program bind a port that is already in use (both then "run" on it).
    allow_reuse_address = os.name != "nt"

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


class IPv6Server(Server):
    address_family = socket.AF_INET6


def make_servers():
    """One or two listening servers. "localhost" listens on 127.0.0.1 and ::1, so the browser never
    waits for a failed IPv6 attempt (that costs about 2 seconds per request on Windows)."""
    if HOST in ("0.0.0.0", "::", ""):
        try:
            return [DualStackServer(("::", PORT), Handler)]
        except (OSError, AttributeError, ValueError):
            pass  # no IPv6 on this machine - fall back to IPv4 only
        return [Server(("0.0.0.0", PORT), Handler)]
    if HOST == "localhost":
        servers = [Server(("127.0.0.1", PORT), Handler)]
        try:
            servers.append(IPv6Server(("::1", PORT), Handler))
        except OSError as e:
            if e.errno in (errno.EADDRINUSE, errno.EACCES) or getattr(e, "winerror", None) in (10048, 10013):
                # another program has [::1]:PORT - "localhost" would reach it instead of us
                servers[0].server_close()
                raise
            # otherwise: no IPv6 loopback on this machine
        except (AttributeError, ValueError):
            pass
        return servers
    return [Server((HOST, PORT), Handler)]


def main():
    servers = make_servers()
    print("Gig Dice Tracker running on http://%s:%d" % ("localhost" if HOST in ("0.0.0.0", "::", "") else HOST, PORT))
    print("  Overlay (OBS browser source): /overlay   Control panel: /control")
    print("  Control key: %s" % ("set" if CONTROL_KEY else "none (anyone with the URL can control)"))
    for extra in servers[1:]:
        threading.Thread(target=extra.serve_forever, daemon=True).start()
    try:
        servers[0].serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
