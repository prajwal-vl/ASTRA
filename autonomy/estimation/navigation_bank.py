"""Fault-tolerant navigation: a bank of filters, one for every combination of the navigation sensors.

Why: a single filter mixes every sensor together. By the time a slowly drifting sensor is noticed, the estimate is already
wrong. The filter is also too sure of itself, so it can reject the working sensors and never recover.

How it works:
1. Every filter shares the IMU, with its real noise level, so slow drift can't be mistaken for IMU noise. Attitude comes
   only from the gyro and star tracker. A faulty navigation sensor can't affect it.
2. Each filter uses a different combination of sensors (16 for four sensors, 32 for five). If its sensors and the IMU agree, its innovations
   average to zero. If one of its sensors drifts, they don't.
3. When the trusted combination stops agreeing, a sensor is isolated only if leaving it out explains the readings, and
   leaving out any other sensor doesn't. If that isn't clear, the bank waits and says so. It never guesses.
4. There are several generations of the bank. Each one restarts from the trusted estimate, at different times. After an
   isolation, navigation switches to the oldest generation's filter, which hasn't used the faulty sensor since it
   restarted. This should be before the fault, so there is no bad estimate to recover from.
5. Map error is part of the state and is shared by nearby radar and laser readings. Averaging can't hide it.

6. The IMU can fail too. One extra filter mostly ignores it. If the sensors agree without the IMU, no sensor is isolated
   unless that explanation fits clearly worse. If the IMU is at fault, navigation uses the extra filter.

Only onboard readings are used. State: position, velocity, IMU bias (body frame), map offset.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from simulation.common.math3d import euler_to_rotmat, wrap_angle

SENSORS = ("altimeter", "altimeter_laser", "position", "velocimeter", "velocity_camera")
CHANNELS = (("altimeter", 0), ("altimeter_laser", 0), ("position", 0), ("position", 1), ("position", 2),
            ("velocimeter", 0), ("velocimeter", 1), ("velocimeter", 2), ("velocity_camera", 0), ("velocity_camera", 1))
CH = {c: i for i, c in enumerate(CHANNELS)}
N_STATE = 10


@dataclass
class BankConfig:
    accel_density: float = 0.006         # m/s^2/sqrt(Hz): IMU noise (0.003) plus attitude error
    bias_walk: float = 0.0007            # m/s^2/sqrt(s)
    attitude_gain: float = 0.1
    sigma: dict = field(default_factory=lambda: {"altimeter": [0.7], "altimeter_laser": [0.4], "position": [4.2, 4.2, 6.3],
                                                 "velocimeter": [0.13, 0.13, 0.13], "velocity_camera": [0.11, 0.11]})
    camera_per_m: float = 0.0003         # extra velocity-camera noise for each metre of height
    map_sigma: float = 0.5               # m
    map_length: float = 15.0             # m travelled before the map error changes
    align_s: float = 10.0                # every filter starts together, using all sensors (assumes none fail this early)
    generations: int = 4
    generation_s: float = 10.0
    bin_s: float = 0.5
    windows_s: tuple = (2.0, 5.0, 10.0, 20.0)
    inconsistent: float = 7.0            # sigma: the trusted combination no longer agrees
    consistent: float = 5.0              # sigma: a replacement must agree this well
    margin: float = 2.5                  # sigma: every other replacement must be at least this much worse
    ruled_out: float = 5.5               # every other explanation must be at least this bad before isolating a sensor
    velocimeter_share: float = 0.75      # see _decide()
    loose_density: float = 0.3           # m/s^2/sqrt(Hz): the extra filter that mostly ignores the IMU
    hedge_s: float = 2.0                 # use the lowest possible height after an unclear fault has lasted this long
    report_s: float = 10.0               # report "cannot identify" after this long
    clip: float = 6.0                    # one bad reading can't decide anything


class HeightMap:
    """Vectorised version of the onboard map's bilinear height and gradient."""

    def __init__(self, dem):
        self.dem = dem
        self.grid = all(hasattr(dem, a) for a in ("h", "res", "origin"))

    def height(self, x, y):
        if not self.grid:
            return np.array([self.dem.height(a, b) for a, b in zip(x, y)])
        d, n = self.dem, self.dem.h.shape[0]
        fx = np.clip((x - d.origin) / d.res, 0.0, n - 1.001)
        fy = np.clip((y - d.origin) / d.res, 0.0, n - 1.001)
        i, j = fx.astype(int), fy.astype(int)
        u, v = fx - i, fy - j
        h = d.h
        return (1 - u) * (1 - v) * h[i, j] + u * (1 - v) * h[i + 1, j] + (1 - u) * v * h[i, j + 1] + u * v * h[i + 1, j + 1]

    def gradient(self, x, y):
        e = 0.5 * (self.dem.res if self.grid else 10.0)
        return ((self.height(x + e, y) - self.height(x - e, y)) / (2 * e),
                (self.height(x, y + e) - self.height(x, y - e)) / (2 * e))


class NavigationBank:
    def __init__(self, x0, sigma0, euler0, gravity: float, dem, sensors=SENSORS, cfg: BankConfig | None = None):
        """x0: position and velocity. sigma0: standard deviations of position, velocity and IMU bias."""
        self.cfg = cfg or BankConfig()
        self.map = HeightMap(dem)
        self.g = np.array([0.0, 0.0, -gravity])
        self.sensors = tuple(s for s in SENSORS if s in sensors)
        self.masks = [m for m in range(1 << len(SENSORS))
                      if all(m >> i & 1 == 0 or SENSORS[i] in self.sensors for i in range(len(SENSORS)))]
        self.index = {m: i for i, m in enumerate(self.masks)}
        self.full = max(self.masks, key=lambda m: bin(m).count("1"))
        self.trusted = self.full
        n, G = len(self.masks), self.cfg.generations
        self.n, self.N, self.loose = n, n * G + 1, n * G           # the last filter mostly ignores the IMU
        self.uses = {s: np.array([m >> SENSORS.index(s) & 1 for m in self.masks] * G + [0], bool) for s in SENSORS}
        self.imu_ok = True
        self._set_loose_sensors()
        x = np.concatenate([np.asarray(x0, float)[:6], np.zeros(4)])
        P = np.diag(np.concatenate([np.repeat(sigma0, 3), [self.cfg.map_sigma]]) ** 2)
        self.x = np.tile(x, (self.N, 1))
        self.P = np.tile(P, (self.N, 1, 1))
        self.start = np.zeros(G)                          # when each generation last restarted
        self.theta = np.asarray(euler0, float).copy()
        self.R = euler_to_rotmat(self.theta)
        self.t, self.aligned = 0.0, False
        self.seen: dict[str, float] = {}
        bins = int(round(max(self.cfg.windows_s) / self.cfg.bin_s)) + 1
        self.sums = np.zeros((bins, self.N, len(CHANNELS)))      # innovation sums in each time bin (the newest is last)
        self.counts = np.zeros((bins, len(CHANNELS)))
        self.bin_end = self.cfg.bin_s
        self.stat = np.zeros(self.N)
        self.worst = np.zeros((self.N, len(CHANNELS)))
        self.events: list[dict] = []
        self._clear()
        self.last_innovation: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    def _set_loose_sensors(self) -> None:
        for s in SENSORS:
            self.uses[s][self.loose] = bool(self.trusted >> SENSORS.index(s) & 1)
        self.channel_used = np.array([self.uses[c[0]] for c in CHANNELS]).T

    # ------------------------------------------------------------------ which filter is in use
    def slot(self, mask: int, generation: int = 0) -> int:
        return generation * self.n + self.index[mask]

    @property
    def oldest(self) -> int:
        return int(np.argmin(self.start))

    @property
    def trusted_slot(self) -> int:
        return self.slot(self.trusted, self.oldest)

    @property
    def main(self) -> int:
        """The filter used for navigation."""
        if not self.imu_ok:
            return self.loose
        return self.hedge if self.hedge is not None else self.trusted_slot

    def names(self, mask: int) -> list[str]:
        return [s for i, s in enumerate(SENSORS) if mask >> i & 1]

    # ------------------------------------------------------------------ IMU and attitude
    def update_attitude(self, z) -> None:
        self.theta = wrap_angle(self.theta + self.cfg.attitude_gain * wrap_angle(np.asarray(z, float) - self.theta))

    def predict(self, accel, gyro, dt: float) -> None:
        c = self.cfg
        R = self.R = euler_to_rotmat(self.theta)
        x = self.x
        a = (R @ np.asarray(accel, float) + self.g) - x[:, 6:9] @ R.T
        ds = np.hypot(x[:, 3], x[:, 4]) * dt
        phi = np.exp(-ds / c.map_length)
        x[:, 0:3] += x[:, 3:6] * dt + 0.5 * a * dt * dt
        x[:, 3:6] += a * dt
        x[:, 9] *= phi
        F = np.eye(N_STATE)
        F[0:3, 3:6] = np.eye(3) * dt
        F[0:3, 6:9] = -0.5 * R * dt * dt
        F[3:6, 6:9] = -R * dt
        P = F @ self.P @ F.T
        P[:, 9, :] *= phi[:, None]
        P[:, :, 9] *= phi[:, None]
        qa = np.full(self.N, c.accel_density ** 2 * dt)
        qa[self.loose] = c.loose_density ** 2 * dt
        qb = c.bias_walk ** 2 * dt
        for i in range(3):
            P[:, 3 + i, 3 + i] += qa
            P[:, 6 + i, 6 + i] += qb
        P[:, 9, 9] += c.map_sigma ** 2 * (1.0 - phi ** 2)
        self.P = P
        r, p, _ = self.theta
        cr, sr, cp, sp = np.cos(r), np.sin(r), np.cos(p), np.sin(p)
        cp = np.sign(cp) * max(abs(cp), 1e-3)
        w = np.asarray(gyro, float)
        self.theta = wrap_angle(self.theta + dt * np.array([
            w[0] + (sr * w[1] + cr * w[2]) * sp / cp, cr * w[1] - sr * w[2], (sr * w[1] + cr * w[2]) / cp]))
        self.t += dt

    # ------------------------------------------------------------------ measurements
    def _scalar(self, channel: int, use: np.ndarray, y: np.ndarray, H: np.ndarray, r) -> tuple[float, float]:
        """One reading along one axis, for every filter. `y` is the innovation and `H` is (N, 10) or (10,)."""
        Ph = np.einsum("nij,nj->ni", self.P, H) if H.ndim == 2 else self.P @ H
        S = (np.einsum("ni,ni->n", Ph, H) if H.ndim == 2 else Ph @ H) + r
        e = np.clip(y / np.sqrt(S), -self.cfg.clip, self.cfg.clip)
        self.sums[-1, :, channel] += e                # also for filters that don't use this sensor, to show disagreement
        self.counts[-1, channel] += 1
        k = self.main
        out = float(y[k]), float(S[k])
        idx = np.flatnonzero(use)
        # a wild reading gets less weight, but is never rejected completely, so a filter can't lock working sensors out
        w = np.minimum(1.0, self.cfg.clip / np.maximum(np.abs(y[idx]) / np.sqrt(S[idx]), 1e-9))
        K = Ph[idx] / S[idx, None]
        self.x[idx] += K * (y[idx] * w)[:, None]
        self.P[idx] -= K[:, :, None] * Ph[idx][:, None, :] * w[:, None, None]
        return out

    def update(self, sensor: str, z, delay: float = 0.0) -> None:
        """`z`: radar/laser height of the centre of mass above ground, TRN position, or velocity."""
        z = np.atleast_1d(np.asarray(z, float))
        self.seen[sensor] = self.t
        use = self.uses[sensor] if self.aligned else np.ones(self.N, bool)
        sig = self.cfg.sigma[sensor]
        inn, var = [], []
        if sensor in ("altimeter", "altimeter_laser"):
            x = self.x
            gx, gy = self.map.gradient(x[:, 0], x[:, 1])
            H = np.zeros((self.N, N_STATE))
            H[:, 2], H[:, 9] = 1.0, -1.0
            y = z[0] - (x[:, 2] - self.map.height(x[:, 0], x[:, 1]) - x[:, 9])
            # a wrong sideways position reads the wrong map height. Count that as noise: the rough map's slope can't
            # give a reliable sideways position.
            slope = gx ** 2 * self.P[:, 0, 0] + gy ** 2 * self.P[:, 1, 1]
            a, b = self._scalar(CH[(sensor, 0)], use, y, H, sig[0] ** 2 + slope)
            inn.append(a); var.append(b)
        else:
            extra = 0.0
            if sensor == "velocity_camera":                # it measures ground motion in pixels, so height adds noise
                k = self.main
                extra = self.cfg.camera_per_m * max(float(self.x[k, 2] - self.map.height(self.x[k:k + 1, 0], self.x[k:k + 1, 1])[0]), 0.0)
            for i in range(len(sig)):
                H = np.zeros(N_STATE)
                if sensor == "position":
                    H[i], H[3 + i] = 1.0, -delay
                else:
                    H[3 + i] = 1.0
                a, b = self._scalar(CH[(sensor, i)], use, z[i] - self.x @ H, H, (sig[i] + extra) ** 2)
                inn.append(a); var.append(b)
        self.last_innovation[sensor] = (np.array(inn), np.array(var))

    # ------------------------------------------------------------------ decisions
    def step(self) -> list[dict]:
        """Call after the readings at each time step. Returns any new isolations, unclear results or recoveries."""
        c = self.cfg
        if not self.aligned:
            if self.t < c.align_s:
                return []
            self.aligned = True
            self.sums[:] = 0.0
            self.counts[:] = 0.0
            self.bin_end = self.t + c.bin_s
            for g in range(c.generations):               # staggered, so there is always one old enough
                self.start[g] = self.t - g * c.generation_s
            return []
        if self.t + 1e-9 < self.bin_end:
            return []
        self.bin_end += c.bin_s
        out = self._decide()
        self.sums = np.roll(self.sums, -1, axis=0)
        self.counts = np.roll(self.counts, -1, axis=0)
        self.sums[-1] = 0.0
        self.counts[-1] = 0.0
        g = self.oldest
        if self.t - self.start[g] >= c.generations * c.generation_s and self.stat[self.trusted_slot] < 0.6 * c.inconsistent:
            self._restart(g)
        self.events.extend(out)
        return out

    def _restart(self, g: int) -> None:
        """Restart a generation from the trusted estimate, along with its recent evidence."""
        a, b = g * self.n, (g + 1) * self.n
        k = self.trusted_slot
        x, P, s = self.x[k].copy(), self.P[k].copy(), self.sums[:, k].copy()
        self.x[a:b], self.P[a:b], self.sums[:, a:b] = x, P, s[:, None]
        self.start[g] = self.t

    def _statistics(self) -> None:
        """Largest average innovation over any window, in sigma, for every filter and sensor axis."""
        best = np.zeros((self.N, len(CHANNELS)))
        for w in self.cfg.windows_s:
            b = int(round(w / self.cfg.bin_s))
            n = self.counts[-b:].sum(0)
            s = self.sums[-b:].sum(0)
            ok = n >= 4
            best[:, ok] = np.maximum(best[:, ok], np.abs(s[:, ok]) / np.sqrt(n[ok]))
        self.worst = best
        self.stat = np.where(self.channel_used, best, 0.0).max(1)

    def disagreement(self, sensor: str) -> float:
        """How far this sensor's readings are from the estimate made without it, in sigma. For the log and the app."""
        bit = 1 << SENSORS.index(sensor)
        if sensor not in self.sensors:
            return 0.0
        rest = self.trusted & ~bit
        k = self.slot(rest, self.oldest) if rest else self.trusted_slot
        return float(max(self.worst[k, i] for c, i in CH.items() if c[0] == sensor))

    def height(self, slot: int) -> float:
        x = self.x[slot]
        return float(x[2] - self.map.height(x[0:1], x[1:2])[0])

    def _decide(self) -> list[dict]:
        c = self.cfg
        self._statistics()
        now = float(self.stat[self.trusted_slot])
        if not self.imu_ok:
            return []                                     # without the IMU, there isn't enough evidence to blame a sensor
        if now < c.inconsistent:
            out = []
            if self.unclear_since is not None and now < c.consistent:
                if self.reported:
                    out = [{"t": self.t, "status": "RESOLVED", "sensors": list(self.suspects)}]
                self._clear()
            return out
        # An IMU fault can be told apart from a sensor fault only while a velocimeter can confirm it. Without one, sensor
        # drift looks like real motion to the filter that mostly ignores the IMU. (The IMU is ruled out before the
        # velocimeter is isolated. If the IMU fails after that, it can't be identified.)
        velocimeter = self.trusted >> SENSORS.index("velocimeter") & 1 and self.t - self.seen.get("velocimeter", -1e9) <= 1.0
        imu = float(self.stat[self.loose]) if velocimeter else float("inf")
        have = [i for i in range(len(SENSORS)) if self.trusted >> i & 1]
        fits: list[int] = []
        best_any = float("inf")
        for size in range(1, min(3, len(have))):
            options = sorted((float(self.stat[self.slot(m, self.oldest)]), m) for m in self.masks
                             if m & ~self.trusted == 0 and bin(self.trusted ^ m).count("1") == size)
            best, mask = options[0]
            best_any = min(best_any, best)
            if best < c.consistent:
                fits = [m for s, m in options if s < best + c.margin]
                # never drop two sensors at once unless at least two remain
                # If a remaining sensor measures speed in the direction of the problem, being clearly worse is enough.
                # (Evidence is only kept for 20 s, so waiting too long can lose it.) Without one, a steady position drift
                # can look like real motion, and noise can make a correct filter look worse, so the others must be ruled out.
                others = options[1][0] if len(options) > 1 else float("inf")
                speed_check = self._measures_speed(mask)
                # If only the velocimeter is faulty, removing any other sensor hardly helps. If it helps a lot, there may
                # be two faults that agree with each other (such as radar and TRN drifting the same way).
                # Remember this until the disagreement ends, because the evidence fades.
                alone = self.names(self.trusted ^ mask) == ["velocimeter"]
                if alone and others < c.velocimeter_share * now:
                    self.two_faults_seen = True
                two_faults = alone and self.two_faults_seen
                if two_faults:
                    fits = fits + [m for m in self.masks if m & ~self.trusted == 0 and bin(self.trusted ^ m).count("1") == 2
                                   and m & (self.trusted ^ mask) and float(self.stat[self.slot(m, self.oldest)]) < c.consistent]
                if (len(fits) == 1 and not two_faults and (speed_check or others >= c.ruled_out) and imu >= best + c.margin
                        and len(have) - size >= (2 if size == 2 else 1)):
                    return self._isolate(mask, options)
                if len(fits) == 1:                        # for the cautious height, also keep any that aren't ruled out
                    fits = [m for s, m in options if s < c.ruled_out]
                break                                     # more than one explanation fits: wait for more evidence
        # blame the IMU only if no explanation with one or two faulty sensors fits nearly as well
        if imu < c.consistent and best_any >= max(c.consistent, imu + c.margin):
            return self._imu_fault(imu, best_any)
        if self.unclear_since is None:
            self.unclear_since = self.t
        # While it's unclear, use a cautious filter that fits. For a height problem, use the lowest height, so the lander
        # brakes early instead of too late. For a sideways problem, keep a sensor that measures speed directly: landing
        # depends on sideways speed, and a steady position drift can look like real motion. No sensor is blamed.
        if fits and self.t - self.unclear_since >= c.hedge_s:
            slots = [self.slot(m, self.oldest) for m in fits] + ([self.loose] if imu < c.consistent else [])
            speed = [m for m in fits if self._measures_speed(m)]
            if not self._vertical_problem() and speed:
                self.hedge = min((self.slot(m, self.oldest) for m in speed), key=lambda k: float(self.stat[k]))
            else:
                self.hedge = min(slots, key=self.height)
        if fits:
            self.suspects = sorted({s for m in fits for s in self.names(self.trusted ^ m)}, key=SENSORS.index)
        if not self.reported and self.t - self.unclear_since >= c.report_s:
            self.reported = True
            self.suspects = self.suspects or self.names(self.trusted)
            return [{"t": self.t, "status": "CANNOT_IDENTIFY", "sensors": list(self.suspects)}]
        return []

    def _vertical_problem(self) -> bool:
        """Is the trusted sensors' largest disagreement about height (or vertical speed)?"""
        k = self.trusted_slot
        sensor, axis = CHANNELS[int(np.argmax(np.where(self.channel_used[k], self.worst[k], 0.0)))]
        return sensor in ("altimeter", "altimeter_laser") or axis == 2

    def _measures_speed(self, mask: int) -> bool:
        """Does a sensor in `mask` directly measure speed in the direction where the trusted sensors disagree most?"""
        kept = self.names(mask)
        return "velocimeter" in kept or "velocity_camera" in kept and not self._vertical_problem()

    def _clear(self) -> None:
        self.unclear_since, self.hedge, self.reported, self.suspects = None, None, False, []
        self.two_faults_seen = False

    def _copy_to_all(self, g: int) -> None:
        a, b = g * self.n, (g + 1) * self.n
        for k in range(self.cfg.generations):
            if k != g:
                i, j = k * self.n, (k + 1) * self.n
                self.x[i:j], self.P[i:j], self.sums[:, i:j] = self.x[a:b].copy(), self.P[a:b].copy(), self.sums[:, a:b].copy()

    def _isolate(self, mask: int, options) -> list[dict]:
        out = [{"t": self.t, "status": "RESOLVED", "sensors": list(self.suspects)}] if self.reported else []
        lost = self.names(self.trusted ^ mask)
        evidence = {s: self.disagreement(s) for s in lost}
        before, g = float(self.stat[self.trusted_slot]), self.oldest
        self.trusted = mask
        # the younger generations may have restarted from an estimate that was already wrong, so copy the oldest one
        self._copy_to_all(g)
        k, L = self.slot(mask, g), self.loose
        self.x[L], self.P[L], self.sums[:, L] = self.x[k].copy(), self.P[k].copy(), 0.0
        self._set_loose_sensors()
        self._statistics()
        self._clear()
        return out + [{"t": self.t, "status": "ISOLATED", "sensor": s, "evidence": evidence[s], "statistic": before,
                       "after": float(options[0][0]), "next_best": float(options[1][0]) if len(options) > 1 else None,
                       "remaining": self.names(mask)} for s in lost]

    def _imu_fault(self, stat: float, best: float) -> list[dict]:
        out = [{"t": self.t, "status": "RESOLVED", "sensors": list(self.suspects)}] if self.reported else []
        self.imu_ok = False
        self._clear()
        return out + [{"t": self.t, "status": "IMU_FAULT", "sensor": "imu_accel", "statistic": float(self.stat[self.trusted_slot]),
                       "after": stat, "next_best": best, "remaining": self.names(self.trusted)}]
