"""Small, protected relay between a fault panel (ESP32, Wokwi or panel_simulator.py) and ASTRA.

ASTRA's API has no login and only accepts connections from this computer, so panels never connect to it directly.
This relay does one thing: it passes checked fault-panel messages to /api/hardware/ingest.

    python hardware/panel_relay.py            only this computer (Wokwi's private gateway or the simulator)
    python hardware/panel_relay.py --lan      also devices on your trusted Wi-Fi (a real ESP32)
    python hardware/panel_relay.py --show-key show the key, to copy into secrets.h

Every message is signed with a secret key (HMAC-SHA256). The key is stored outside the project and is never sent.
Messages aren't encrypted, so don't use --lan on public Wi-Fi, and never expose this port to the internet.
Needs Python 3.10 or newer, and no extra packages.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_BODY = 2048
MAX_PER_SECOND = 20
KINDS = {"drift", "dropout", "degradation", "clear"}
SENSORS = {"altimeter", "altimeter_laser", "position", "velocimeter", "velocity_camera"}
_TEXT = re.compile(r"[A-Za-z0-9 ._\-]{1,32}")


def key_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "ASTRA" / "panel_key.txt"


def load_key(path: Path | None = None) -> str:
    """Read the key, or make a new one the first time."""
    path = path or key_path()
    try:
        key = path.read_text().strip()
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_hex(32)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(key)
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise SystemExit(f"The key file isn't valid. Delete it to make a new key: {path}")
    return key


def sign(key: str, body: bytes) -> str:
    return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Relay:
    def __init__(self, key: str, api: str = "http://127.0.0.1:8000", clock=time.monotonic):
        self.key, self.api, self.clock = key, api.rstrip("/"), clock
        self.session = secrets.token_hex(8)          # new each time the relay starts, so old copied messages stop working
        self.last: dict[str, tuple[str, int]] = {}   # device -> (boot id, newest sequence number)
        self.old_boots: set[tuple[str, str]] = set()
        self.recent: list[float] = []
        self.lock = threading.Lock()

    def limit(self) -> None:
        with self.lock:
            now = self.clock()
            self.recent = [t for t in self.recent if now - t < 1.0]
            if len(self.recent) >= MAX_PER_SECOND:
                raise Refused(429, "too many messages")
            self.recent.append(now)

    def check(self, body: bytes, signature: str) -> dict:
        """Return only the checked fields. Nothing else is passed on."""
        if not hmac.compare_digest(sign(self.key, body).encode(), (signature or "").encode("utf-8", "replace")):
            raise Refused(401, "wrong key")
        try:
            m = json.loads(body)
            if not hmac.compare_digest(str(m["session"]).encode(), self.session.encode()):
                raise Refused(409, "new session")     # the panel asks for the new session and tries again
            device, boot, seq, run = m["device_id"], m["boot_id"], m["seq"], m.get("run") or None
            for text in (device, boot, *([run] if run else [])):
                if not isinstance(text, str) or not _TEXT.fullmatch(text):
                    raise ValueError("bad text")
            if type(seq) is not int or seq < 0:
                raise ValueError("bad sequence number")
            faults = []
            for f in m.get("faults") or []:
                if f["channel"] not in SENSORS or f["kind"] not in KINDS:
                    raise ValueError("bad fault")
                value, axis = f.get("value"), f.get("axis")
                if value is not None and (not isinstance(value, (int, float)) or not -100.0 <= value <= 100.0):
                    raise ValueError("bad value")
                if axis is not None and (type(axis) is not int or not 0 <= axis <= 2):
                    raise ValueError("bad axis")
                faults.append({"channel": f["channel"], "kind": f["kind"], "value": value, "axis": axis})
            if len(faults) > 12:
                raise ValueError("too many faults")
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as e:
            raise Refused(400, "bad message") from e
        with self.lock:
            old = self.last.get(device)
            if (device, boot) in self.old_boots or (old and old[0] == boot and seq <= old[1]):
                raise Refused(409, "repeated message")
            if old is None and len(self.last) >= 8:
                raise Refused(429, "too many panels")
            if old and old[0] != boot:
                if len(self.old_boots) >= 10_000:
                    raise Refused(429, "too many restarts: restart the relay")
                self.old_boots.add((device, old[0]))
            self.last[device] = (boot, seq)
        return {"device_id": device, "boot_id": boot, "seq": seq, "faults": faults, **({"run": run} if run else {})}

    def forward(self, packet: dict) -> dict:
        req = urllib.request.Request(self.api + "/api/hardware/ingest", json.dumps(packet).encode(),
                                     {"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                reply = json.load(r)
        except urllib.error.HTTPError as e:
            try:
                text = json.load(e).get("detail")
            except ValueError:
                text = None
            raise Refused(409 if e.code in (404, 422) else 502, str(text or "ASTRA refused the message")[:120]) from e
        except (OSError, ValueError) as e:
            raise Refused(503, "ASTRA isn't running") from e
        return {"ok": not reply.get("ignored"), "run": reply.get("run", ""), "message": str(reply.get("message", ""))[:120],
                "active": sorted(reply.get("active_faults") or {})}


def handler(relay: Relay):
    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version, timeout = "ASTRA-panel-relay", "", 5

        def reply(self, status: int, data: dict) -> None:
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def run(self, job) -> None:
            try:
                relay.limit()
                self.reply(200, job())
            except Refused as e:
                self.reply(e.status, {"ok": False, "message": str(e)})

        def do_GET(self):
            if self.path != "/hello":
                return self.reply(404, {"ok": False, "message": "not found"})
            self.run(lambda: {"ok": True, "session": relay.session})

        def do_POST(self):
            if self.path != "/panel":
                return self.reply(404, {"ok": False, "message": "not found"})

            def job():
                try:
                    size = int(self.headers.get("Content-Length") or -1)
                except ValueError as e:
                    raise Refused(400, "bad size") from e
                if not 0 < size <= MAX_BODY:
                    raise Refused(413, "bad size")
                return relay.forward(relay.check(self.rfile.read(size), self.headers.get("X-Panel-Signature", "")))
            self.run(job)

        def log_message(self, fmt, *args):
            if not args or not str(args[0]).startswith("GET /hello"):
                print(time.strftime("%H:%M:%S"), self.client_address[0], fmt % args)
    return Handler


def main() -> None:
    a = argparse.ArgumentParser(description="Protected relay between a fault panel and ASTRA")
    a.add_argument("--lan", action="store_true", help="accept panels on your trusted Wi-Fi, not just this computer")
    a.add_argument("--port", type=int, default=8090)
    a.add_argument("--api", default="http://127.0.0.1:8000")
    a.add_argument("--show-key", action="store_true", help="show the secret key, then exit")
    o = a.parse_args()
    key = load_key()
    if o.show_key:
        print(key)
        return
    host = "0.0.0.0" if o.lan else "127.0.0.1"
    server = ThreadingHTTPServer((host, o.port), handler(Relay(key, o.api)))
    print(f"Panel relay running on {host}:{o.port}. Press Ctrl+C to stop.")
    if o.lan:
        print("Other devices on this network can reach it, but need the key. Use only trusted Wi-Fi.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
