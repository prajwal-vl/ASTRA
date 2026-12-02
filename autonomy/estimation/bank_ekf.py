"""Lets a mission use the navigation bank in place of LanderEKF, with the same methods and state layout."""
from __future__ import annotations

import numpy as np

from autonomy.estimation.navigation_bank import SENSORS, NavigationBank

ATTITUDE_SIGMA = 0.0007              # rad, gyro + star tracker


class BankEKF:
    def __init__(self, cfg, x0: np.ndarray, gravity: float, dem, sensors, bank_cfg=None):
        self.cfg = cfg
        self.dem = dem
        self.bank = NavigationBank(x0[:6], (cfg.init_pos_std, cfg.init_vel_std, cfg.init_bias_std), x0[6:9], gravity, dem,
                                   sensors, bank_cfg)
        self.last_innovation: dict[str, dict] = {}
        self.rejected = 0                         # the bank gives wild readings less weight, but never rejects them
        self.noise_scale: dict[str, float] = {}   # not used: unclear sensors are handled by the bank itself
        self.events: list[dict] = []

    # ------------------------------------------------------------------ the same state layout as LanderEKF
    @property
    def t(self) -> float:
        return self.bank.t

    @property
    def x(self) -> np.ndarray:
        b = self.bank.x[self.bank.main]
        return np.concatenate([b[0:6], self.bank.theta, b[6:9]])

    @property
    def P(self) -> np.ndarray:
        b = self.bank.P[self.bank.main]
        out = np.zeros((12, 12))
        i = np.r_[0:6, 9:12]
        out[np.ix_(i, i)] = b[:9, :9]
        out[6:9, 6:9] = np.eye(3) * ATTITUDE_SIGMA ** 2
        return out

    @property
    def map_offset(self) -> float:
        """Estimated difference between the real ground and the onboard map below the lander [m]."""
        return float(self.bank.x[self.bank.main, 9])

    def sigma(self) -> np.ndarray:
        return np.sqrt(np.diag(self.P))

    def position_sigma_h(self) -> float:
        P = self.bank.P[self.bank.main]
        return float(np.sqrt(P[0, 0] + P[1, 1]))

    # ------------------------------------------------------------------ readings
    def predict(self, accel, gyro, dt: float) -> None:
        self.bank.predict(accel, gyro, dt)
        self.events.extend(self.bank.step())

    def update_attitude(self, z) -> None:
        self.bank.update_attitude(z)

    def _update(self, sensor: str, z, delay: float = 0.0) -> bool:
        self.bank.update(sensor, z, delay)
        y, S = self.bank.last_innovation[sensor]
        trusted = bool(self.bank.trusted >> SENSORS.index(sensor) & 1)
        self.last_innovation[sensor] = {"t": self.t, "innovation": y.tolist(), "nis": float(np.sum(y ** 2 / S)),
                                        "S_diag": S.tolist(), "accepted": trusted}
        return trusted

    def update_position(self, z, dry: bool = False, delay: float = 0.0) -> bool:
        return self._update("position", z, delay)

    def update_velocity(self, z, dry: bool = False) -> bool:
        return self._update("velocimeter", z)

    def update_velocity_camera(self, z, dry: bool = False) -> bool:
        return self._update("velocity_camera", z)

    def update_altimeter(self, z, dry: bool = False, channel: str = "altimeter") -> bool:
        return self._update(channel, z)
