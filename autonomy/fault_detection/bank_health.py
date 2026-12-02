"""Reports the navigation bank's decisions to guidance, the decision log and the app.

The bank decides which sensors to trust. This class only keeps records. It has the same methods as the other sensor-health
monitors, so missions can use any of them. Truth is stored only for the chart.
"""
from __future__ import annotations

from collections import deque

import numpy as np

from autonomy.estimation.bank_ekf import BankEKF

HEIGHT = ("altimeter", "altimeter_laser", "position")
SIDEWAYS = ("position", "velocimeter", "velocity_camera")
FRESH_S = {"altimeter": 0.5, "altimeter_laser": 0.5, "position": 1.6, "velocimeter": 0.6, "velocity_camera": 1.5}
CHART_EVERY = {"altimeter": 6, "altimeter_laser": 6, "position": 1, "velocimeter": 3, "velocity_camera": 2}
VERTICAL = {"position": 2, "velocimeter": 2}
LABEL = {"altimeter": "radar", "altimeter_laser": "laser", "position": "TRN", "velocimeter": "velocimeter",
         "velocity_camera": "velocity camera", "imu_accel": "IMU"}


class _Value:
    def __init__(self):
        self.value = 0.0


class BankHealthMonitor:
    def __init__(self, ekf: BankEKF, channels: tuple, buffer: int = 600):
        self.ekf, self.bank = ekf, ekf.bank
        self.channels = tuple(channels)
        self.threshold = self.bank.cfg.inconsistent
        self.status = {c: "OK" for c in self.channels}
        self.cusum = {c: _Value() for c in self.channels}      # how far each sensor is from the estimate made without it
        self.innov_mean = {c: 0.0 for c in (*self.channels, "imu_accel")}
        self.first: dict[str, dict] = {}
        self.events: list[dict] = []
        self.recovery: dict = {}                               # never needed: there's no bad estimate to recover from
        self.unclear, self.unclear_sensors = False, []
        self.seen: dict[str, float] = {}
        self.t = 0.0
        self._n = {c: 0 for c in self.channels}
        self.buf = {c: deque(maxlen=buffer) for c in self.channels}
        self._checked = -1.0

    # ------------------------------------------------------------------ inputs
    def update(self, t, channel, innovation, s_diag, meas, truth) -> list[dict]:
        self.t = t
        self.seen[channel] = t
        axis = VERTICAL.get(channel, 0)
        e = float(np.atleast_1d(innovation)[axis]) / float(np.sqrt(max(np.atleast_1d(s_diag)[axis], 1e-9)))
        self.innov_mean[channel] = 0.97 * self.innov_mean[channel] + 0.03 * e
        self._n[channel] += 1
        if self._n[channel] % CHART_EVERY[channel] == 0:
            self.buf[channel].append((round(t, 2), round(float(np.atleast_1d(meas)[axis]), 3),
                                      round(float(np.atleast_1d(truth)[axis]), 3), round(e, 3), round(self.cusum[channel].value, 2)))
        return []

    def poll(self, t: float) -> list[dict]:
        """New decisions since the last call."""
        self.t = t
        out: list[dict] = []
        pending, self.ekf.events = self.ekf.events, []
        for e in pending:
            out += self._convert(e)
        if self.bank.aligned and t - self._checked >= 0.5:
            self._checked = t
            for c in self.channels:
                self.cusum[c].value = self.bank.disagreement(c)
            conflict = float(self.bank.stat[self.bank.trusted_slot]) >= self.threshold and self.bank.imu_ok
            for c in self.channels:
                if self.status[c] == "ISOLATED":
                    continue
                if conflict and self.cusum[c].value >= self.threshold:
                    if self.status[c] == "OK":
                        self.status[c] = "SUSPECT"
                        out.append({"t": t, "channel": c, "status": "SUSPECT", "cusum": self.cusum[c].value,
                                    "threshold": self.threshold, "direction": self._direction(c)})
                elif not conflict:
                    self.status[c] = "OK"
        self.events.extend(out)
        return out

    def _direction(self, channel: str) -> str:
        return "positive" if self.innov_mean[channel] >= 0 else "negative"

    def _convert(self, e: dict) -> list[dict]:
        if e["status"] in ("ISOLATED", "IMU_FAULT"):
            c = e["sensor"]
            self.status[c] = "ISOLATED"
            self.first.setdefault(c, {})["isolated"] = e["t"]
            rest = ", ".join(LABEL[s] for s in e["remaining"])
            if e["status"] == "IMU_FAULT":
                why = (f"{rest} agree with each other ({e['after']:.1f} sigma) but not with the IMU ({e['statistic']:.1f} sigma). "
                       "No other explanation fits")
            else:
                nxt = "no other choice" if e["next_best"] is None else f"the next best choice: {e['next_best']:.1f} sigma"
                why = (f"the trusted sensors disagreed ({e['statistic']:.1f} sigma). Without this one, {rest} and the IMU agree "
                       f"({e['after']:.1f} sigma; {nxt})")
            self.first[c].setdefault("suspect", e["t"])
            return [{"t": e["t"], "channel": c, "status": "ISOLATED", "cusum": e.get("evidence", e["statistic"]),
                     "threshold": self.threshold, "cross_check": e["after"], "confirmed_by": why,
                     "direction": self._direction(c), "comparison": self.evidence()}]
        heights = [s for s in e["sensors"] if s in HEIGHT]
        if e["status"] == "CANNOT_IDENTIFY":
            self.unclear, self.unclear_sensors = bool(heights), heights
            why = "more than one explanation fits the readings, so no sensor is isolated yet"
        else:
            self.unclear, self.unclear_sensors = False, []
            why = "the faulty sensor was found, or the sensors agree again"
        return [{"t": e["t"], "channel": "heights", "status": e["status"], "sensors": list(e["sensors"]), "confirmed_by": why,
                 "comparison": self.evidence()}]

    # ------------------------------------------------------------------ used by guidance
    def isolated(self, channel: str) -> bool:
        return self.status.get(channel) == "ISOLATED"

    def working(self, channel: str, t: float) -> bool:
        """Configured, not isolated and still reporting. A sensor that stops reporting counts as lost."""
        return (channel in self.channels and self.status[channel] != "ISOLATED"
                and t - self.seen.get(channel, -1e9) <= FRESH_S[channel])

    def fresh(self, t: float) -> list[str]:
        return [c for c in HEIGHT if self.working(c, t)]

    def missing(self, t: float) -> list[str]:
        return [c for c in self.channels if c in self.seen and self.status[c] != "ISOLATED" and t - self.seen[c] > FRESH_S[c]]

    def problems(self) -> list[str]:
        """Every current problem, most serious first."""
        out = []
        if self.seen and not any(self.working(c, self.t) for c in SIDEWAYS):
            out.append("sideways_lost")
        if self.unclear:
            out.append("heights_unclear")
        if self.seen and not self.working("velocimeter", self.t):
            out.append("speed_lost")
        if any(s == "ISOLATED" for c, s in self.status.items() if c != "velocimeter"):
            out.append("reduced")
        return out

    def nav_state(self) -> str:
        return (self.problems() or ["normal"])[0]

    def evidence(self) -> dict:
        b = self.bank
        return {"trusted": b.names(b.trusted), "agreement_sigma": round(float(b.stat[b.trusted_slot]), 2),
                "without_imu_sigma": round(float(b.stat[b.loose]), 2), "limit_sigma": self.threshold,
                "disagreement_sigma": {c: round(v.value, 2) for c, v in self.cusum.items()}, "pairs": []}

    def snapshot(self) -> dict:
        b, k = self.bank, self.bank.main
        s = np.sqrt(np.diag(b.P[k]))
        return {"channels": {c: {"status": self.status[c], "cusum": round(self.cusum[c].value, 2), "threshold": self.threshold,
                                 "mean_innovation": round(self.innov_mean[c], 3), "first": self.first.get(c)} for c in self.channels},
                "cross": {"cusum": round(float(b.stat[b.trusted_slot]), 2), "threshold": self.threshold},
                "k": 0.0, "isolate_factor": 1.0, "series": {c: list(v) for c, v in self.buf.items()},
                "altimeter_pair": None, "cross_series": [], "events": self.events[-10:],
                "bank": {**self.evidence(), "filters": b.N, "imu_ok": b.imu_ok, "unclear": b.unclear_since is not None,
                         "suspects": list(b.suspects), "using_lower_height": b.hedge is not None,
                         "missing": self.missing(self.t), "state": self.nav_state(), "problems": self.problems(),
                         "sigma_position_m": [round(float(v), 2) for v in s[0:3]],
                         "sigma_velocity_mps": [round(float(v), 3) for v in s[3:6]], "map_offset_m": round(float(b.x[k, 9]), 2)}}
