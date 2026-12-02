"""A virtual fault panel. It sends the same signed messages as the ESP32 firmware, so it can test the whole link without
a board. It isn't real hardware.

    python hardware/panel_simulator.py radar 1.0 --seconds 30

It turns on one fault, resends it every second like the firmware, then turns it off.
"""
from __future__ import annotations

import argparse
import json
import secrets
import time
import urllib.error
import urllib.request

try:
    from hardware.panel_relay import load_key, sign
except ImportError:
    from panel_relay import load_key, sign

SENSORS = {"radar": "altimeter", "laser": "altimeter_laser", "trn": "position", "velocimeter": "velocimeter",
           "camera": "velocity_camera"}


class Panel:
    def __init__(self, key: str, url: str = "http://127.0.0.1:8090", device_id: str = "virtual-panel"):
        self.key, self.url, self.device_id = key, url.rstrip("/"), device_id
        self.boot_id, self.seq, self.session, self.run = secrets.token_hex(4), 0, "", ""

    def _call(self, path: str, body: bytes | None = None) -> tuple[int, dict]:
        headers = {"Content-Type": "application/json", "X-Panel-Signature": sign(self.key, body)} if body else {}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, body, headers), timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def send(self, faults: list[dict]) -> tuple[int, dict]:
        for _ in range(2):
            if not self.session:
                self.session = self._call("/hello")[1].get("session", "")
            self.seq += 1
            body = json.dumps({"session": self.session, "device_id": self.device_id, "boot_id": self.boot_id, "seq": self.seq,
                               "run": self.run, "faults": faults}).encode()
            status, reply = self._call("/panel", body)
            if reply.get("message") != "new session":
                break
            self.session = ""                          # the relay restarted
        if reply.get("run"):
            self.run = reply["run"]
        return status, reply


def main() -> None:
    a = argparse.ArgumentParser(description="Virtual fault panel (not real hardware)")
    a.add_argument("sensor", choices=SENSORS)
    a.add_argument("rate", type=float, help="drift each second (m/s for heights, m/s^2 for speeds)")
    a.add_argument("--seconds", type=float, default=30.0)
    a.add_argument("--url", default="http://127.0.0.1:8090")
    o = a.parse_args()
    panel = Panel(load_key(), o.url)
    print(panel.send([]))
    end = time.monotonic() + o.seconds
    try:
        while time.monotonic() < end:
            print(panel.send([{"channel": SENSORS[o.sensor], "kind": "drift", "value": o.rate}]))
            time.sleep(1.0)
    finally:
        print(panel.send([{"channel": SENSORS[o.sensor], "kind": "clear"}]))


if __name__ == "__main__":
    main()
