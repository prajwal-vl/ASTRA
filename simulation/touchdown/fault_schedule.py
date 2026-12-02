"""Scheduled sensor faults for ASTRA TOUCHDOWN.

A schedule entry fires when its trigger is met - mission time (`trigger="time"`, `at` seconds, 0 = from the
start) or height above ground (`trigger="agl"`, `at` metres, fires on the way down) - and optionally clears
after `duration` seconds. Kinds:
  drift        slowly growing bias, `value` = rate per second (the "sensor that lies")
  dropout      no measurements at all
  degradation  noise multiplied by `value` (>= 1)
The scheduler only acts on the sensor suite; the autonomy stack is never told.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

KINDS = ("drift", "dropout", "degradation")
TRIGGERS = ("time", "agl")


@dataclass
class ScheduledFault:
    channel: str
    kind: str = "drift"
    trigger: str = "time"
    at: float = 0.0
    value: float = 0.5
    axis: int | None = None
    duration: float | None = None
    state: str = "pending"            # pending -> active -> cleared
    t_on: float | None = None
    t_off: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def schedule_conflict(existing: list[ScheduledFault], new: ScheduledFault, now: float = 0.0) -> str | None:
    """Explain why `new` could overlap another fault on the same sensor, or return None.

    Clearing one fault can also clear a newer fault on that sensor. Height triggers have no known time, so they
    can't share a sensor with another fault that hasn't cleared.
    """
    def window(f: ScheduledFault) -> tuple[float, float] | None:
        if f.t_on is not None:
            start = f.t_on
        elif f.trigger == "time":
            start = max(f.at, now)
        else:
            return None
        return start, (math.inf if f.duration is None else start + f.duration)

    b = window(new)
    for f in existing:
        if f.channel != new.channel or f.state == "cleared":
            continue
        a = window(f)
        if a is None or b is None or (a[0] <= b[1] and b[0] <= a[1]):     # touching ends also count as an overlap
            return (f"{new.channel} already has a {f.kind} fault that could overlap this one; use another sensor, "
                    "or separate time-based faults with end times")
    return None


class FaultScheduler:
    def __init__(self, entries: list | None = None, channels: set[str] | None = None):
        self.channels = channels
        self.entries: list[ScheduledFault] = []
        for e in entries or []:
            self.add(e)

    def add(self, e: dict | ScheduledFault) -> ScheduledFault:
        f = e if isinstance(e, ScheduledFault) else ScheduledFault(**{k: v for k, v in e.items()
                                                                       if k in ScheduledFault.__dataclass_fields__})
        if f.kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if f.trigger not in TRIGGERS:
            raise ValueError(f"trigger must be one of {TRIGGERS}")
        if self.channels is not None and f.channel not in self.channels:
            raise ValueError(f"unknown sensor channel {f.channel}")
        if f.kind == "degradation" and f.value < 1.0:
            raise ValueError("degradation factor must be >= 1")
        if f.duration is not None and f.duration <= 0:
            raise ValueError("duration must be positive")
        f.state, f.t_on, f.t_off = "pending", None, None
        self.entries.append(f)
        return f

    def update(self, mission) -> None:
        t = mission.t
        agl = None
        for f in self.entries:
            if f.state == "pending":
                if f.trigger == "agl":
                    agl = mission._agl_true() if agl is None else agl
                    due = t > 0.0 and agl <= f.at
                else:
                    due = t + 1e-9 >= f.at
                if due:
                    self._activate(mission, f)
            elif f.state == "active" and f.duration is not None and t >= f.t_on + f.duration:
                self._clear(mission, f)

    @staticmethod
    def _activate(mission, f: ScheduledFault) -> None:
        s = mission.sensors
        f.state, f.t_on = "active", round(mission.t, 3)
        if f.kind == "drift":
            mission.inject_drift(f.channel, f.value, f.axis)
            return                                    # inject_drift logs its own event
        if f.kind == "dropout":
            s.set_dropout(f.channel, True)
        else:
            s.set_degradation(f.channel, f.value)
        mission._event("injection", f"Scheduled fault: {f.channel} {f.kind}"
                       + (f" x{f.value:g}" if f.kind == "degradation" else "")
                       + f" ({f.trigger} trigger at {f.at:g}{' s' if f.trigger == 'time' else ' m AGL'})")

    @staticmethod
    def _clear(mission, f: ScheduledFault) -> None:
        s = mission.sensors
        f.state, f.t_off = "cleared", round(mission.t, 3)
        if f.kind == "drift":
            s.drift.pop(f.channel, None)
        elif f.kind == "dropout":
            s.set_dropout(f.channel, False)
        else:
            s.set_degradation(f.channel, 1.0)
        mission._event("injection", f"Scheduled fault cleared: {f.channel} {f.kind} after {f.duration:g} s")

    def snapshot(self) -> list[dict]:
        return [f.to_dict() for f in self.entries]
