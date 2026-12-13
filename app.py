"""Windows launcher for GigDiceTracker.exe (built with build_exe.ps1).

Double-click: the server starts on this PC only, the control panel opens in the browser,
and the game is saved in %LOCALAPPDATA%\\GigDiceTracker. Close the window to stop it.

Options (for a shortcut or the command line):
  --port 9000      another port (default 8080)
  --lan            also reachable from other devices in your network, e.g. a phone as control panel
  --key SECRET     control key: only browsers that opened /control?key=SECRET once can control
                   (recommended with --lan; also enables the player links for remote play)
  --no-browser     don't open the control panel on start
"""
import argparse
import os
import socket
import sys
import threading
import webbrowser

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
# The game is saved per Windows user: %LOCALAPPDATA%\GigDiceTracker (falls back to ~/.gigdicetracker elsewhere)
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".gigdicetracker"),
                        "GigDiceTracker" if os.environ.get("LOCALAPPDATA") else "")


def move_old_save(state_file):
    """Earlier builds saved next to the .exe in data\\state.json - take that game along once."""
    old = os.path.join(APP_DIR, "data", "state.json")
    if FROZEN and os.path.isfile(old) and not os.path.exists(state_file):
        try:
            os.makedirs(os.path.dirname(state_file), exist_ok=True)
            os.replace(old, state_file)
            try:
                os.rmdir(os.path.dirname(old))   # only if empty
            except OSError:
                pass
        except OSError as e:
            print("Could not move the old save from %s: %s" % (old, e))


def lan_address():
    """This PC's address in the local network (no traffic is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return None


def tracker_running(port):
    """Is a Gig Dice Tracker already answering on this port?"""
    import json
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/state" % port, timeout=1.5) as r:
            return "dice" in json.loads(r.read().decode("utf-8")).get("state", {})
    except Exception:
        return False


def start_servers(server, port, explicit):
    """Start on `port`. If it is taken by another program and no port was chosen, try the next ones.
    Returns (servers, port), or (None, port) when a tracker already runs there."""
    for p in range(port, port + (1 if explicit else 20)):
        server.PORT = p
        try:
            return server.make_servers(), p
        except OSError as e:
            if tracker_running(p):
                return None, p
            print("Port %d is taken by another program (%s)." % (p, e.strerror or e))
    return [], port


def wait_and_exit(code):
    if FROZEN:   # keep the console window open so the message can be read
        try:
            input("\nPress Enter to close.")
        except (EOFError, KeyboardInterrupt):   # no console input (started hidden / redirected)
            pass
    sys.exit(code)


def main():
    ap = argparse.ArgumentParser(prog="GigDiceTracker", description="Gig Dice Tracker - OBS overlay + control panel")
    ap.add_argument("--port", type=int, default=None, help="port (default 8080, or the next free one)")
    ap.add_argument("--lan", action="store_true", help="reachable from other devices in your network")
    ap.add_argument("--key", default=os.environ.get("CONTROL_KEY", ""), help="control key")
    ap.add_argument("--no-browser", action="store_true", help="don't open the control panel")
    args = ap.parse_args()

    # server.py reads its settings from the environment when it is imported
    explicit = args.port is not None or bool(os.environ.get("PORT"))
    port = args.port or int(os.environ.get("PORT") or 8080)
    os.environ["PORT"] = str(port)
    os.environ["HOST"] = "0.0.0.0" if args.lan else os.environ.get("HOST", "localhost")
    os.environ["CONTROL_KEY"] = args.key
    if not os.environ.get("STATE_FILE"):
        os.environ["STATE_FILE"] = os.path.join(DATA_DIR, "state.json")
        move_old_save(os.environ["STATE_FILE"])

    import server
    wanted = port
    servers, port = start_servers(server, port, explicit)
    key_q = "?key=" + args.key if args.key else ""
    if servers is None:
        print("The Gig Dice Tracker is already running on port %d - opening its control panel." % port)
        if not args.no_browser:
            webbrowser.open("http://localhost:%d/control%s" % (port, key_q))
        wait_and_exit(0)
    if not servers:
        print("Could not start: port %d is taken by another program." % wanted)
        print("Start it with another port, e.g.:  GigDiceTracker.exe --port 9000")
        wait_and_exit(1)

    base = "http://localhost:%d" % port
    print("=" * 64)
    print(" Gig Dice Tracker")
    print("=" * 64)
    print(" Control panel:   %s/control" % base)
    print(" OBS overlay:     %s/overlay   (Browser source, 1920x1080)" % base)
    print(" Start page:      %s/" % base)
    if args.lan:
        ip = lan_address()
        if ip:
            print(" From your phone: http://%s:%d/control" % (ip, port))
        if not args.key:
            print("\n WARNING: --lan without --key - anyone in your network can control the game.")
    if port != wanted:
        print("\n NOTE: port %d was taken, so this runs on port %d. Use these addresses in OBS," % (wanted, port))
        print("       or free port %d (or start with --port) to keep the usual ones." % wanted)
    if args.key:
        print("\n Control key is set. Open the control panel once with ?key=<your key>.")
    print("\n Game saved in:   %s" % os.path.dirname(server.STATE_FILE))
    print(" Close this window to stop the tracker.")
    print("=" * 64)
    sys.stdout.flush()

    for extra in servers[1:]:
        threading.Thread(target=extra.serve_forever, daemon=True).start()
    if not args.no_browser:
        url = base + "/control" + key_q
        threading.Timer(0.5, webbrowser.open, (url,)).start()
    try:
        servers[0].serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
