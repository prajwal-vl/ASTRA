"""Hardware fault-panel bridge (e.g. an ESP32 in Wokwi or on a desk) for ASTRA TOUCHDOWN.

The device POSTs packets of fault commands; each packet is also a heartbeat. If a device goes silent for longer
than `timeout_s`, every fault it applied is cleared and an event is logged - a stale panel must never leave the
simulated vehicle with a fault nobody is controlling any more (staleness is itself treated as a fault).

A panel owns the faults it adds, with one per sensor. It can't change or clear faults set by the app, a schedule or
another panel. Sending the same fault again changes nothing, so a drift keeps growing. Repeated and old messages are
ignored, and faults never carry over into a new mission.
"""
from __future__ import annotations

import math
import threading
import time
import uuid
from dataclasses import dataclass, field

KINDS = ("drift", "dropout", "degradation", "clear")


@dataclass
class DeviceState:
    device_id: str
    last_seen: float
    packets: int = 0
    applied: dict = field(default_factory=dict)      # channel -> {"kind", "value"}
    stale: bool = False
    boot_id: str | None = None        # changes each time the panel starts
    seq: int = -1
    run: str | None = None            # the mission its faults belong to
    ignored: int = 0
    message: str = ""


class HardwareBridge:
    def __init__(self, timeout_s: float = 5.0, clock=time.monotonic):
        self.timeout_s = timeout_s
        self.clock = clock
        self.devices: dict[str, DeviceState] = {}
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ apply / clear on a mission
    @staticmethod
    def _apply(mission, channel: str, kind: str, value: float | None, axis: int | None) -> None:
        s = mission.sensors
        if channel not in s.channels:
            raise ValueError(f"unknown sensor channel {channel}")
        if kind == "drift":
            if value:
                mission.inject_drift(channel, float(value), axis)
            else:
                s.drift.pop(channel, None)
        elif kind == "dropout":
            s.set_dropout(channel, bool(value))
        elif kind == "degradation":
            if value is not None and value < 1.0:
                raise ValueError("degradation factor must be >= 1")
            s.set_degradation(channel, float(value or 1.0))
        elif kind == "clear":
            HardwareBridge._clear(mission, channel)

    @staticmethod
    def _clear(mission, channel: str) -> None:
        s = mission.sensors
        s.drift.pop(channel, None)
        if channel in s.channels:
            s.set_dropout(channel, False)
            s.set_degradation(channel, 1.0)

    @staticmethod
    def run_id(mission) -> str:
        """A different id for every mission, so an old panel message can't change a new mission."""
        if not hasattr(mission, "_panel_run"):
            mission._panel_run = uuid.uuid4().hex[:8]
        return mission._panel_run

    def _check(self, mission, d: DeviceState, f: dict) -> dict:
        """Check one command without changing anything."""
        s, ch, kind, value, axis = mission.sensors, f["channel"], f.get("kind", "drift"), f.get("value"), f.get("axis")
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if ch not in s.channels:
            raise ValueError(f"unknown sensor channel {ch}")
        if value is not None and not math.isfinite(float(value)):
            raise ValueError("value must be a normal number")
        if kind == "degradation" and value is not None and value < 1.0:
            raise ValueError("degradation factor must be >= 1")
        if kind == "drift" and axis is not None and axis >= s.channels[ch].dim:
            raise ValueError(f"{ch} has no axis {axis}")
        off = kind == "clear" or (kind in ("drift", "dropout") and not value) or (kind == "degradation" and (value or 1.0) <= 1.0)
        c = s.channels[ch]
        if ch not in d.applied and (ch in s.drift or c.forced_dropout or c.spec.degradation != 1.0):
            if off:
                return {}                             # not this panel's fault, so leave it alone
            raise ValueError(f"{ch} already has a fault that this panel didn't set")
        if off:
            return {"channel": ch, "kind": "clear", "value": None, "axis": None}
        return {"channel": ch, "kind": kind, "value": bool(value) if kind == "dropout" else float(value), "axis": axis}

    def ingest(self, mission, device_id: str, faults: list[dict], boot_id: str | None = None, seq: int | None = None,
               run: str | None = None) -> dict:
        now, current = self.clock(), self.run_id(mission)
        with self._lock:
            d = self.devices.get(device_id) or DeviceState(device_id, now)
            if boot_id is not None and seq is not None:
                if d.boot_id == boot_id and seq <= d.seq:
                    d.ignored += 1                    # repeated or out of order: it doesn't count as a new heartbeat either
                    return {"device_id": device_id, "applied": [], "packets": d.packets, "ignored": True, "run": current,
                            "active_faults": dict(d.applied), "message": "repeated or old message ignored"}
                d.boot_id, d.seq = boot_id, seq
            self.devices[device_id] = d
            d.last_seen, d.packets, d.stale = now, d.packets + 1, False
            if d.run != current:                      # these faults belonged to an earlier mission
                d.applied.clear()
                d.run = current
            if faults and run is not None and run != current:
                d.message = "new mission: turn the fault off and on again"
                return {"device_id": device_id, "applied": [], "packets": d.packets, "ignored": True, "run": current,
                        "active_faults": {}, "message": d.message}
            try:
                # check everything first, so a message with one bad command changes nothing
                commands = [c for c in (self._check(mission, d, f) for f in faults or []) if c]
                if len({c["channel"] for c in commands}) != len(commands):
                    raise ValueError("send only one command per sensor")
            except (KeyError, TypeError, ValueError) as e:
                d.message = str(e)
                raise
            applied = []
            for c in commands:
                ch, new = c["channel"], {k: c[k] for k in ("kind", "value", "axis")}
                if c["kind"] == "clear":
                    if ch not in d.applied:
                        continue
                    self._clear(mission, ch)
                    del d.applied[ch]
                elif d.applied.get(ch) == new:
                    continue                          # the same again: a drift keeps its start time
                else:
                    if ch in d.applied:
                        self._clear(mission, ch)
                    self._apply(mission, ch, c["kind"], c["value"], c["axis"])
                    d.applied[ch] = new
                applied.append({"channel": ch, "kind": c["kind"], "value": c["value"]})
            d.message = "ok"
        if applied:
            mission._event("injection", f"Hardware panel {device_id}: " +
                           ", ".join(f"{a['channel']} {a['kind']}" + (f" {a['value']:g}" if isinstance(a['value'], (int, float))
                                                                      and not isinstance(a['value'], bool) else "")
                                     for a in applied))
        return {"device_id": device_id, "applied": applied, "packets": d.packets, "ignored": False, "run": current,
                "active_faults": dict(d.applied), "message": "ok"}

    def check_stale(self, mission) -> list[str]:
        """Clear the faults of every device silent for longer than timeout_s. Returns the devices cleared."""
        now = self.clock()
        cleared = []
        with self._lock:
            stale = [d for d in self.devices.values() if not d.stale and now - d.last_seen > self.timeout_s]
            for d in stale:
                d.stale = True
        for d in stale:
            if mission is None or d.run != self.run_id(mission):
                d.applied.clear()                     # a new mission has none of these faults
            for ch in list(d.applied):
                self._clear(mission, ch)
            if d.applied and mission is not None:
                mission._event("injection", f"Hardware panel {d.device_id} silent for > {self.timeout_s:g} s: "
                                            f"cleared its faults on {', '.join(d.applied)} (stale link treated as a fault)")
            d.applied.clear()
            cleared.append(d.device_id)
        return cleared

    def status(self) -> list[dict]:
        now = self.clock()
        with self._lock:
            return [{"device_id": d.device_id, "seconds_since_seen": round(now - d.last_seen, 2), "packets": d.packets,
                     "stale": d.stale or now - d.last_seen > self.timeout_s, "active_faults": dict(d.applied),
                     "ignored": d.ignored, "message": d.message}
                    for d in self.devices.values()]

    def start_watchdog(self, get_session) -> None:
        """Background 1 Hz staleness check against the current touchdown session (idempotent)."""
        if self._thread and self._thread.is_alive():
            return

        def loop():
            while True:
                time.sleep(1.0)
                s = get_session()
                if s is None or getattr(s, "mission", None) is None:
                    continue
                with s.lock:
                    self.check_stale(s.mission)

        self._thread = threading.Thread(target=loop, name="hardware-watchdog", daemon=True)
        self._thread.start()


bridge = HardwareBridge()
