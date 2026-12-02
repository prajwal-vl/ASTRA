"""Optional sensor-health rules (PHASE_1_PLAN.md). Off unless HealthRules.robust is True.

The standard monitor judges height sensors partly by how much they disagree with the EKF. Just after a sensor is
isolated, the EKF itself can be wrong, so an honest sensor can look like the liar. These rules add:

1. Recovery. After any isolation, the remaining height sensors can't be isolated just for disagreeing with the EKF.
   Direct comparisons between sensors keep running, so a second fault can still be found.
2. Decisions that depend on which height sensors are working (fresh and not isolated):
     three   a sensor must disagree with the other two, which agree (an optional EKF tiebreak can choose radar/laser)
     two     the direct comparison and a trusted EKF must point to the same sensor
     one     never isolated
   Otherwise the result is "cannot identify", not a guess. Isolated and old readings are never evidence.
3. A navigation state that says what has been lost, so guidance can choose a suitable response.

Only onboard readings are used.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from autonomy.fault_detection.sensor_health import SensorHealthMonitor, _Cusum

HEIGHT = ("altimeter", "altimeter_laser", "position")
FRESH_S = {"altimeter": 0.5, "altimeter_laser": 0.5, "position": 1.6, "velocimeter": 0.6}
# (first, second): attribute holding the CUSUM of (first - second)
PAIRS = {("altimeter", "altimeter_laser"): "cross_alt", ("altimeter", "position"): "cross",
         ("altimeter_laser", "position"): "cross_laser"}
PAIR_FRESH_S = 2.5
CUSUM_CAP = 4.0                      # x threshold; without a limit, a settled disagreement could last for hours


@dataclass
class HealthRules:
    robust: bool = False             # False = the standard monitor, unchanged
    recovery_s: float = 25.0         # time before EKF-based evidence can count again
    settle_mean: float = 1.0         # recovery ends only if the mean normalised innovation is within this limit
    window_s: float = 30.0           # readings kept for the three-way comparison
    min_samples: int = 6             # TRN fixes needed (2 Hz)
    min_gap_m: float = 3.0           # smallest radar-laser gap that TRN can be asked to settle
    evidence: float = 6.9            # log-likelihood ratio needed (ln 1000) after allowing for the map error
    agree_sigmas: float = 2.5        # the other two sensors must agree within this many sigmas
    map_sigma_m: float = 1.5         # map error shared by nearby TRN readings, so averaging can't remove it
    map_error_sigmas: float = 2.0    # the score must still be clear if the shared map error is this large
    recovery_speed_sigma: float = 1.0   # extra speed uncertainty during recovery (m/s), used for TRN delay
    ekf_tiebreak: bool = False       # optional: let the EKF choose between radar and laser when it can be trusted
    direct_only: bool = False        # never use the EKF to isolate a height sensor (it can be wrong before we notice)
    unclear_s: float = 10.0          # an unresolved disagreement this long is reported as "cannot identify"


class RobustSensorHealthMonitor(SensorHealthMonitor):
    def __init__(self, rules: HealthRules, channels: tuple):
        super().__init__(channels=channels)
        self.rules = rules
        self.t = 0.0
        self.recovery: dict[str, dict] = {}      # channel -> {"start", "until", "state"}
        self.cross_laser = _Cusum(1, self.cfg.k)  # laser vs TRN
        self.samples: deque = deque()             # (t, radar - TRN, laser - TRN, radar variance, laser variance)
        self.seen: dict[str, float] = {}
        self.pair_seen: dict[str, float] = {}     # CUSUM attribute -> time of its last comparison
        self.unclear = False
        self.unclear_sensors: list[str] = []
        self._unclear_since: float | None = None
        self._new_sample = False
        self._split_start = 0.0                   # last time the radar-laser CUSUM was 0 (estimated start of a split)
        self.comparison: dict = {}                # latest three-way evidence, for the log and the app

    # ------------------------------------------------------------------ inputs
    def update(self, t, channel, innovation, s_diag, meas, truth):
        self.t = t
        self.seen[channel] = t
        self._drop_unusable(t)
        if channel in self.recovery:
            self.grace[channel] = t + 1.0         # the standard monitor then keeps this channel's EKF evidence at 0
        else:
            self.grace.pop(channel, None)
        changes = super().update(t, channel, innovation, s_diag, meas, truth)
        self._end_recovery(t, channel)
        return changes

    def _compared(self, name: str, t: float) -> None:
        self.pair_seen[name] = t
        c, cap = getattr(self, name), CUSUM_CAP * self.cfg.h_cross
        np.minimum(c.gp, cap, out=c.gp)
        np.minimum(c.gn, cap, out=c.gn)

    def cross_check(self, t, alt_meas, alt_sigma, trn_height, trn_sigma) -> None:
        super().cross_check(t, alt_meas, alt_sigma, trn_height, trn_sigma)
        self._compared("cross", t)

    def cross_check_altimeters(self, t, a, sa, b, sb) -> None:
        super().cross_check_altimeters(t, a, sa, b, sb)
        self._compared("cross_alt", t)
        if self.cross_alt.value == 0.0:
            self._split_start = t

    def compare_laser(self, t: float, laser_minus_trn: float, laser_var: float) -> None:
        self.cross_laser.update(np.array([laser_minus_trn / np.sqrt(laser_var)]))
        self._compared("cross_laser", t)

    def compare_heights(self, t: float, radar_minus_trn: float, laser_minus_trn: float,
                        radar_var: float, laser_var: float) -> None:
        """Add one TRN fix and its difference from each altimeter, moved to the same time by the caller."""
        self.samples.append((t, float(radar_minus_trn), float(laser_minus_trn), float(radar_var), float(laser_var)))
        while self.samples and t - self.samples[0][0] > self.rules.window_s:
            self.samples.popleft()
        self.compare_laser(t, laser_minus_trn, laser_var)
        self._new_sample = True

    # ------------------------------------------------------------------ which evidence can be used
    def fresh(self, t: float) -> list[str]:
        """Height sensors that are reporting and not isolated."""
        return [ch for ch in HEIGHT if ch in self.cusum and self.status[ch] != "ISOLATED"
                and t - self.seen.get(ch, -1e9) <= FRESH_S[ch]]

    def three_fresh(self, t: float) -> bool:
        return len(self.fresh(t)) == 3

    def missing(self, t: float) -> list[str]:
        """Monitored sensors that aren't isolated but have stopped reporting. Recorded only: the states don't cover this."""
        return [ch for ch in self.channels if self.seen and self.status[ch] != "ISOLATED"
                and t - self.seen.get(ch, -1e9) > FRESH_S[ch]]

    def ekf_trusted(self, t: float) -> bool:
        return (not self.recovery and self.status["velocimeter"] == "OK"
                and t - self.seen.get("velocimeter", -1e9) <= FRESH_S["velocimeter"])

    def _drop_unusable(self, t: float) -> None:
        """Forget comparisons that use an isolated sensor, or a sensor or comparison that has gone quiet."""
        working = self.fresh(t)
        for (a, b), name in PAIRS.items():
            if a not in working or b not in working or t - self.pair_seen.get(name, -1e9) > PAIR_FRESH_S:
                c = getattr(self, name)
                c.gp[:] = 0
                c.gn[:] = 0

    def heights_disagree(self) -> bool:
        return max(getattr(self, n).value for n in PAIRS.values()) > 0.5 * self.cfg.h_cross

    # ------------------------------------------------------------------ recovery
    def _start_recovery(self, t: float, isolated: str) -> None:
        for ch in HEIGHT:
            if ch not in self.cusum or self.status[ch] == "ISOLATED":
                self.recovery.pop(ch, None)
                continue
            self.cusum[ch].gp[:] = 0
            self.cusum[ch].gn[:] = 0
            self.status[ch] = "OK"
            self.recovery[ch] = {"start": t, "until": t + self.rules.recovery_s, "state": "recovering"}
        # restart only the comparisons that used the isolated sensor
        pairs = [getattr(self, name) for pair, name in PAIRS.items() if isolated in pair]
        for c in pairs:
            c.gp[:] = 0
            c.gn[:] = 0
        if pairs:
            self.samples.clear()
            if not self.unclear:                  # a reported disagreement is closed (and logged) by _track_unclear
                self._unclear_since = None

    def _end_recovery(self, t: float, channel: str) -> None:
        r = self.recovery.get(channel)
        if r is None or t < r["until"]:
            return
        if abs(self.innov_mean[channel]) <= self.rules.settle_mean:
            del self.recovery[channel]
        else:
            r["state"] = "uncertain"              # EKF evidence still doesn't count; direct comparisons still do

    # ------------------------------------------------------------------ decisions
    def _common_cause(self, t: float) -> dict | None:
        # an isolated, old or disagreeing height sensor can't be used as proof against the velocimeter
        working = self.fresh(t)
        if self.heights_disagree() or "altimeter" not in working or "position" not in working:
            return None
        return super()._common_cause(t)

    def _evaluate(self, t: float, channel: str) -> list[dict]:
        working = self.fresh(t)
        out: list[dict] = []
        if len(working) == 3:
            out = self._three_way(t)
        else:                                     # old three-way evidence can't settle a new disagreement
            self.samples.clear()
            self._new_sample = False
            self.comparison = {}
        if not out:
            out = self._ekf_rules(t, channel, working)
        for e in [e for e in out if e["status"] == "ISOLATED"]:
            self._start_recovery(t, e["channel"])
        out = out + self._track_unclear(t)
        self.events.extend(out)
        return out

    def _isolate(self, t: float, channel: str, why: str, positive: bool, **extra) -> list[dict]:
        """Isolate a sensor. Every robust rule uses this check: the last working height sensor is never isolated."""
        if channel in HEIGHT and not any(ch != channel for ch in self.fresh(t)):
            return []
        self.status[channel] = "ISOLATED"
        first = self.first.setdefault(channel, {})
        first.setdefault("suspect", t)
        first["isolated"] = t
        return [{"t": t, "channel": channel, "status": "ISOLATED", "cusum": self.cusum[channel].value,
                 "threshold": self.cfg.h[channel], "cross_check": self.cross.value, "cross_threshold": self.cfg.h_cross,
                 "confirmed_by": why, "direction": "positive" if positive else "negative", **extra}]

    def _trn_off(self) -> bool:
        h = self.cfg.h_cross
        return self.cross.value > h and self.cross_laser.value > h and self.cross.sign == self.cross_laser.sign

    def _three_way(self, t: float) -> list[dict]:
        """Decide only when a new TRN fix has arrived."""
        if not self._new_sample:
            return []
        self._new_sample = False
        r, h = self.rules, self.cfg.h_cross
        if len(self.samples) < r.min_samples:
            return []
        a = np.array(self.samples)
        recent = a[-r.min_samples:]
        n = len(recent)
        radar, laser = float(recent[:, 1].mean()), float(recent[:, 2].mean())
        var_r, var_l = float(recent[:, 3].mean()), float(recent[:, 4].mean())
        gap = radar - laser                        # the TRN error cancels here
        # Use only fixes since the radar and laser split: earlier ones hold no evidence, only noise that adds up.
        # > 0: TRN supports the laser (radar is wrong); < 0: TRN supports the radar (laser is wrong)
        s = a[a[:, 0] > self._split_start]
        enough = len(s) >= r.min_samples
        score = float(np.sum(0.5 * (s[:, 1] ** 2 / s[:, 3] - s[:, 2] ** 2 / s[:, 4])))
        # A fixed map error moves every fix the same way, so more fixes make a wrong answer look more certain.
        # Remove the largest allowed effect (in either direction) before using the score.
        worst = r.map_error_sigmas * r.map_sigma_m * abs(float(np.sum(s[:, 1] / s[:, 3] - s[:, 2] / s[:, 4])))
        score = float(np.sign(score)) * max(abs(score) - worst, 0.0)
        split = self.cross_alt.value > h
        self.comparison = {"t": round(t, 2), "samples": len(a), "samples_since_split": len(s),
                           "radar_laser": round(gap, 2), "radar_trn": round(radar, 2),
                           "laser_trn": round(laser, 2), "score": round(score, 2)}

        def agrees(mean: float, var: float) -> bool:
            return abs(mean) <= r.agree_sigmas * float(np.sqrt(var / n + r.map_sigma_m ** 2))

        bad = None
        if split and enough and abs(gap) >= r.min_gap_m:
            if score >= r.evidence and radar * gap > 0 and agrees(laser, var_l):
                bad, positive, why = "altimeter", radar > 0, "radar disagrees with both the laser and TRN, which agree"
            elif score <= -r.evidence and laser * gap < 0 and agrees(radar, var_r):
                bad, positive, why = "altimeter_laser", laser > 0, "laser disagrees with both the radar and TRN, which agree"
        elif self._trn_off() and self.cross_alt.value < 0.5 * h and radar * laser > 0:
            bad, positive, why = "position", radar < 0, "TRN disagrees with both the radar and laser, which agree"
        if bad is None:
            return []
        return self._isolate(t, bad, f"three-sensor comparison: {why}", positive, comparison=self.evidence())

    def _ekf_rules(self, t: float, channel: str, working: list[str]) -> list[dict]:
        """EKF evidence can warn about any sensor. It can help isolate one only when it can be trusted."""
        if channel in self.recovery:
            return []
        # an unnoticed velocimeter fault can pull the EKF off, so direct_only never uses it against a height sensor
        trusted = self.ekf_trusted(t) and not self.rules.direct_only
        if (trusted and "altimeter_laser" not in self.cusum and working == ["altimeter", "position"]
                and channel in working):
            n = len(self.events)                  # landers without a laser keep the standard radar-TRN decisions
            out = super()._evaluate(t, channel)
            del self.events[n:]                   # _evaluate adds the events once
            return out
        cc = self._common_cause(t)
        if cc:
            return [cc]
        out = []
        g, h = self.cusum[channel].value, self.cfg.h[channel]
        positive = self.cusum[channel].sign > 0
        if self.status[channel] == "OK" and g > h:
            self.status[channel] = "SUSPECT"
            self.first.setdefault(channel, {})["suspect"] = t
            out.append({"t": t, "channel": channel, "status": "SUSPECT", "cusum": g, "threshold": h,
                        "direction": "positive" if positive else "negative"})
        if self.status[channel] != "SUSPECT":
            return out
        # a lying height sensor can also make the velocimeter look wrong, so wait until the heights agree
        if channel == "velocimeter":
            if g > self.cfg.isolate_factor * h and not self.heights_disagree():
                out += self._isolate(t, channel, f"CUSUM > {self.cfg.isolate_factor}·h", positive)
            return out
        if not trusted or channel not in working:
            return out
        if len(working) == 3:
            other = {"altimeter": "altimeter_laser", "altimeter_laser": "altimeter"}.get(channel)
            if not self.rules.ekf_tiebreak or other is None:
                return out
        elif len(working) == 2:
            other = next(ch for ch in working if ch != channel)
        else:
            return out
        pair = (channel, other) if (channel, other) in PAIRS else (other, channel)
        c = getattr(self, PAIRS[pair])
        if c.value <= self.cfg.h_cross or g / h < self.cusum[other].value / self.cfg.h[other]:
            return out
        if len(working) == 2:                     # the comparison and the EKF must show the same error direction
            size, sign = self._vertical(channel)
            if size <= h or sign != (c.sign if pair[0] == channel else -c.sign):
                return out
            why = "comparison with the other working height sensor, and the EKF agrees"
        else:
            why = "radar/laser comparison, with the EKF as a tiebreak"
        return out + self._isolate(t, channel, why, positive, comparison=self.evidence())

    def _track_unclear(self, t: float) -> list[dict]:
        """Report each unresolved height disagreement once, and once more when it is resolved."""
        h, working = self.cfg.h_cross, self.fresh(t)
        over = [p for p, name in PAIRS.items() if set(p) <= set(working) and getattr(self, name).value > h]
        if self.unclear:
            # a third sensor can join: that is still the same disagreement, so it isn't reported again
            joined = set(self.unclear_sensors).union(*[p for p in over if set(p) & set(self.unclear_sensors)])
            self.unclear_sensors = [ch for ch in HEIGHT if ch in joined]
            gone = [ch for ch in self.unclear_sensors if ch not in working]
            settled = all(getattr(self, name).value < 0.5 * h for pair, name in PAIRS.items()
                          if set(pair) <= set(self.unclear_sensors))
            if not gone and not settled:
                return []
            why = ("the sensors agree again" if not gone else
                   ", ".join(f"{ch} was isolated" if self.status[ch] == "ISOLATED" else f"{ch} stopped reporting" for ch in gone))
            ev = {"t": t, "channel": "heights", "status": "RESOLVED", "sensors": list(self.unclear_sensors),
                  "confirmed_by": why, "comparison": self.evidence()}
            self.unclear, self.unclear_sensors, self._unclear_since = False, [], None
            return [ev]
        if len(working) == 3 and ("altimeter", "altimeter_laser") not in over and not self._trn_off():
            over = []
        if not over:
            if not self.heights_disagree():
                self._unclear_since = None
            return []
        if self._unclear_since is None:
            self._unclear_since = t
        if t - self._unclear_since < self.rules.unclear_s:
            return []
        self.unclear = True
        self.unclear_sensors = [ch for ch in HEIGHT if any(ch in p for p in over)]
        return [{"t": t, "channel": "heights", "status": "CANNOT_IDENTIFY", "sensors": list(self.unclear_sensors),
                 "comparison": self.evidence(),
                 "confirmed_by": "height sensors disagree, but the evidence doesn't show which one is wrong"}]

    # ------------------------------------------------------------------ results for guidance, the log and the app
    def problems(self) -> list[str]:
        """Every active problem, most serious first."""
        lost = {ch for ch, s in self.status.items() if s == "ISOLATED"}
        out = []
        if {"velocimeter", "position"} <= lost:
            out.append("sideways_lost")
        if self.unclear:
            out.append("heights_unclear")
        if "velocimeter" in lost:
            out.append("speed_lost")
        if lost & set(HEIGHT):
            out.append("reduced")
        return out

    def nav_state(self) -> str:
        return (self.problems() or ["normal"])[0]

    def pairs(self) -> list[dict]:
        """Usable direct comparisons, with their age."""
        working = self.fresh(self.t)
        return [{"pair": list(p), "cusum": round(getattr(self, n).value, 1), "threshold": self.cfg.h_cross,
                 "age_s": round(self.t - self.pair_seen[n], 2)}
                for p, n in PAIRS.items() if set(p) <= set(working) and n in self.pair_seen]

    def evidence(self) -> dict:
        return {**self.comparison, "pairs": self.pairs()}

    def snapshot(self) -> dict:
        s = super().snapshot()
        s["robust"] = {"recovery": {c: {"state": r["state"], "until": round(r["until"], 1)} for c, r in self.recovery.items()},
                       "cannot_identify": self.unclear, "unclear_sensors": list(self.unclear_sensors),
                       "state": self.nav_state(), "problems": self.problems(), "comparison": self.evidence()}
        return s
