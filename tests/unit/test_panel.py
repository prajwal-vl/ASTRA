"""Fault panel: ownership, repeated messages, new missions, and the protected relay."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.orchestration.hardware import HardwareBridge
from hardware.panel_relay import MAX_PER_SECOND, Refused, Relay, handler, load_key, sign
from hardware.panel_simulator import Panel
from simulation.touchdown.mission import TouchdownConfig, TouchdownMission

DRIFT = {"channel": "altimeter", "kind": "drift", "value": 0.8}
KEY = "ab" * 32


def mission():
    return TouchdownMission(TouchdownConfig(), fast=True)


def test_repeating_a_drift_keeps_it_growing():
    b, m = HardwareBridge(), mission()
    b.ingest(m, "p", [DRIFT])
    for _ in range(300):
        m.step()
        assert b.ingest(m, "p", [DRIFT])["applied"] == []
    assert m.sensors.drift["altimeter"]["t0"] == 0.0 and m.sensors.drift_bias("altimeter", m.t) == pytest.approx(0.8 * m.t)
    b.ingest(m, "p", [{**DRIFT, "value": 0.5}])                          # a new value is a new fault
    assert m.sensors.drift["altimeter"]["t0"] == pytest.approx(m.t)
    b.ingest(m, "p", [{"channel": "altimeter", "kind": "dropout", "value": True}])     # only one fault per sensor
    assert "altimeter" not in m.sensors.drift and m.sensors.channels["altimeter"].forced_dropout
    b.ingest(m, "p", [{"channel": "altimeter", "kind": "clear"}])
    assert not m.sensors.channels["altimeter"].forced_dropout and b.status()[0]["active_faults"] == {}


def test_a_panel_cannot_touch_faults_it_does_not_own():
    b, m = HardwareBridge(clock=lambda: now[0]), mission()
    now = [0.0]
    m.inject_drift("altimeter", 1.0)
    b.ingest(m, "p", [{"channel": "altimeter", "kind": "clear"}, {"channel": "position", "kind": "drift", "value": 0.0}])
    assert m.sensors.drift["altimeter"]["rate"] == 1.0
    with pytest.raises(ValueError, match="didn't set"):
        b.ingest(m, "p", [DRIFT])
    b.ingest(m, "p", [{"channel": "position", "kind": "drift", "value": 0.6}])
    with pytest.raises(ValueError):
        b.ingest(m, "other", [{"channel": "position", "kind": "dropout", "value": True}])
    now[0] = 10.0                                                        # both go silent: only their own faults are cleared
    b.check_stale(m)
    assert set(m.sensors.drift) == {"altimeter"}


def test_one_bad_command_changes_nothing():
    b, m = HardwareBridge(), mission()
    for bad in ({"channel": "nope", "kind": "drift", "value": 1.0}, {"channel": "altimeter", "kind": "drift", "value": 1.0, "axis": 2},
                {"channel": "velocimeter", "kind": "degradation", "value": 0.5}, {"channel": "position", "kind": "drift", "value": 2.0},
                {"channel": "velocimeter", "kind": "drift", "value": float("nan")}):
        with pytest.raises(ValueError):
            b.ingest(m, "p", [{"channel": "position", "kind": "drift", "value": 1.0}, bad])
        assert m.sensors.drift == {}


def test_old_messages_restarts_and_new_missions():
    now = [0.0]
    b, m = HardwareBridge(clock=lambda: now[0]), mission()
    run = b.ingest(m, "p", [], "boot1", 1)["run"]
    assert b.ingest(m, "p", [DRIFT], "boot1", 2, run)["applied"]
    now[0] = 4.0
    assert b.ingest(m, "p", [{"channel": "altimeter", "kind": "clear"}], "boot1", 2, run)["ignored"]
    assert "altimeter" in m.sensors.drift
    now[0] = 5.5
    assert b.check_stale(m) == ["p"]                                     # a repeated message isn't a heartbeat
    assert b.ingest(m, "p", [DRIFT], "boot2", 1, run)["applied"]         # a restarted panel can reconnect
    m2 = mission()
    r = b.ingest(m2, "p", [DRIFT], "boot2", 2, run)                      # this command was meant for the old mission
    assert r["ignored"] and r["run"] != run and m2.sensors.drift == {} and b.status()[0]["active_faults"] == {}
    m2.inject_drift("altimeter", 0.3)                                    # set by the app in the new mission
    now[0] = 20.0
    b.check_stale(m2)
    assert "altimeter" in m2.sensors.drift


def packet(relay, seq=1, boot="b1", **over):
    return json.dumps({"session": relay.session, "device_id": "p", "boot_id": boot, "seq": seq, "faults": [DRIFT], **over}).encode()


def test_relay_checks_every_message():
    r = Relay(KEY)
    ok = packet(r)
    assert r.check(ok, sign(KEY, ok))["faults"][0]["channel"] == "altimeter"

    def status(body, signature=None):
        with pytest.raises(Refused) as e:
            r.check(body, sign(KEY, body) if signature is None else signature)
        return e.value.status
    assert status(ok) == 409                                             # a copied message
    assert status(packet(r, 2), "0" * 64) == status(packet(r, 2), "") == status(packet(r, 2), "é") == 401
    assert status(packet(r, 2, session="old")) == 409
    for bad in ({"seq": -1}, {"seq": True}, {"device_id": "a/../b"}, {"run": "<x>"}, {"faults": [{"channel": "imu_accel", "kind": "drift"}]},
                {"faults": [{**DRIFT, "value": 1e9}]}, {"faults": [{**DRIFT, "value": float("nan")}]}, {"faults": [DRIFT] * 13},
                {"faults": 5}, {"faults": [{**DRIFT, "axis": 7}]}):
        assert status(packet(r, **{"seq": 2, **bad})) == 400, bad
    assert status(b"[]") == status(b"not json") == 400
    new = packet(r, 1, "b2")
    out = r.check(new, sign(KEY, new))                                   # a restarted panel
    assert "session" not in out and status(packet(r, 99)) == 409         # messages from before the restart stay blocked
    other = Relay(KEY)                                                   # a restarted relay refuses every old message
    with pytest.raises(Refused):
        other.check(new, sign(KEY, new))


def test_relay_limits_and_key(tmp_path):
    r = Relay(KEY, clock=lambda: 1.0)
    for _ in range(MAX_PER_SECOND):
        r.limit()
    with pytest.raises(Refused):
        r.limit()
    path = tmp_path / "a" / "key.txt"
    key = load_key(path)
    assert len(key) == 64 and load_key(path) == key                      # made once, then reused
    path.write_text("short")
    with pytest.raises(SystemExit):
        load_key(path)


def test_whole_link_from_virtual_panel_to_mission():
    b, box = HardwareBridge(), [mission()]

    class Api(BaseHTTPRequestHandler):
        def do_POST(self):
            d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert self.path == "/api/hardware/ingest"
            try:
                code, out = 200, b.ingest(box[0], d["device_id"], d["faults"], d["boot_id"], d["seq"], d.get("run"))
            except ValueError as e:
                code, out = 422, {"detail": str(e)}
            body = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    servers = []

    def serve(h):
        s = ThreadingHTTPServer(("127.0.0.1", 0), h)
        servers.append(s)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{s.server_address[1]}"
    try:
        relay = Relay(KEY, serve(Api))
        panel = Panel(KEY, serve(handler(relay)))
        assert panel.send([])[0] == 200 and panel.run
        status, reply = panel.send([DRIFT])
        assert status == 200 and reply["active"] == ["altimeter"] and "altimeter" in box[0].sensors.drift
        relay.session = "0" * 16                                         # the relay restarts: the panel reconnects by itself
        assert panel.send([DRIFT])[0] == 200
        box[0] = mission()                                               # a new mission starts without the fault
        assert not panel.send([DRIFT])[1]["ok"] and box[0].sensors.drift == {}
        assert panel.send([DRIFT])[1]["ok"] and "altimeter" in box[0].sensors.drift
        assert panel.send([{"channel": "altimeter", "kind": "clear"}])[0] == 200 and box[0].sensors.drift == {}
        assert Panel("cd" * 32, panel.url).send([DRIFT])[0] == 401       # wrong key
        relay.api = "http://127.0.0.1:1"
        assert panel.send([])[0] == 503                                  # ASTRA isn't running
    finally:
        for s in servers:
            s.shutdown()
            s.server_close()
