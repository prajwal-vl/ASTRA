"""ASTRA TOUCHDOWN mission runner.

Rates (fixed, independent of rendering / websocket publishing):
  physics 100 Hz (RK4) | sensors per-channel | EKF predict 100 Hz | controller 20 Hz
  perception 1 Hz (below assessment altitude) | prediction 1 Hz | telemetry 10 Hz
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, dataclass, field

import numpy as np

from autonomy.control.lander_mpc import LanderMPCConfig, LanderMPCController
from autonomy.control.lander_pid import LanderPIDConfig, LanderPIDController
from autonomy.control.descent_profile import desired_velocity
from autonomy.decision.audit import DecisionAudit
from autonomy.decision.touchdown_supervisor import SupervisorConfig, TouchdownSupervisor
from autonomy.estimation.bank_ekf import BankEKF
from simulation.touchdown.tuning import apply_tuning
from autonomy.estimation.lander_ekf import LABELS, EKFConfig, LanderEKF
from autonomy.fault_detection.bank_health import BankHealthMonitor
from autonomy.fault_detection.robust_health import FRESH_S, HealthRules, RobustSensorHealthMonitor
from autonomy.fault_detection.sensor_health import SensorHealthMonitor
from autonomy.framework import StateObservationManager, TimestampedEstimate
from autonomy.planning.landing_perception import LidarConfig, OrbitalDEM, PerceivedHazardMap
from autonomy.planning.landing_site import DiversionConfig, DiversionPlanner, LandingSiteAssessor, SiteCriteria
from autonomy.prediction.touchdown_predictor import TouchdownPredictor
from shared.enums import TouchdownPhase as Ph
from simulation.common.math3d import euler_to_quat
from simulation.common.rng import SeedManager
from simulation.touchdown.environment import G0, Atmosphere, PlanetConfig
from simulation.touchdown.lander import ActuatorCommand, Lander, LanderParams
from simulation.touchdown.sensors import LanderSensorSuite, SensorConfig
from simulation.touchdown.terrain import Terrain, TerrainConfig
from simulation.worlds import apply_sunlight, apply_to_lander

PHYSICS_DT = 0.01
CONTROL_DT = 0.05
PERCEPTION_DT = 1.0
TELEMETRY_DT = 0.1
HEALTH_WARMUP_S = 15.0

# responses to lost navigation (PHASE_1_PLAN.md); each change is one step from the original settings
SLOW_DESCENT = 0.6          # x final-descent rate factor
LONGER_HOVER = 1.5          # x hover time
UNCLEAR_NOISE = 2.0         # x normal uncertainty for height sensors that disagree
FUEL_EXTRA = 1.10
NEAR_LANDING_AGL = 150.0    # m
HOLD_SIDEWAYS_AGL = 8.0     # m
TOUCHDOWN_SPEED = 0.7       # m/s, the descent profile's final speed


CAMERA_DECIDE_AGL = 100.0    # camera: below this height, look for a SAFE site if this one is UNCERTAIN [m]
CAMERA_URGENT_AGL = 40.0     # camera: below this height, don't wait for a second scan [m]
CAMERA_MIN_WAIT_S = 3.0      # camera: shortest time between site changes that aren't urgent [s]


@dataclass
class TouchdownLimits:
    """Touchdown success envelope (vehicle-specific; defaults = the original ASTRA lander)."""
    max_vertical_speed: float = 2.5     # m/s
    max_horizontal_speed: float = 1.2   # m/s
    max_tilt_deg: float = 10.0
    max_slope_deg: float = 12.0
    max_rock_height: float = 0.4        # m under the footprint


@dataclass
class TouchdownConfig:
    seed: int = 42
    controller: str = "pid"                 # pid | mpc | ppo
    environment: str = "mars"               # mars | moon (selects planet + terrain presets, see apply_environment_preset)
    initial_position: list[float] = field(default_factory=lambda: [-650.0, 320.0, 2900.0])
    initial_velocity: list[float] = field(default_factory=lambda: [32.0, -14.0, -62.0])
    initial_euler_deg: list[float] = field(default_factory=lambda: [3.0, -4.0, 0.0])
    target: list[float] = field(default_factory=lambda: [0.0, 0.0])
    planet: PlanetConfig = field(default_factory=PlanetConfig)
    terrain: TerrainConfig = field(default_factory=TerrainConfig)
    lander: LanderParams = field(default_factory=LanderParams)
    sensors: SensorConfig = field(default_factory=SensorConfig)
    ekf: EKFConfig = field(default_factory=EKFConfig)
    supervisor: SupervisorConfig = field(default_factory=SupervisorConfig)
    lidar: LidarConfig = field(default_factory=LidarConfig)
    site: SiteCriteria = field(default_factory=SiteCriteria)
    diversion: DiversionConfig = field(default_factory=DiversionConfig)
    pid: LanderPIDConfig = field(default_factory=LanderPIDConfig)
    mpc: LanderMPCConfig = field(default_factory=LanderMPCConfig)
    ppo_checkpoint: str | None = None
    enable_diversion: bool = True
    sensor_health: bool = True              # lying-sensor monitor (CUSUM + cross-check) with isolation
    hover_scan: bool = True                 # PID/MPC: arrest the descent over each pad and scan before committing
    hover_agl: float = 80.0                 # m above the pad (kept above the classic 70 m diversion floor)
    hover_s: float = 4.0                    # seconds of stable hover while the lidar scans at 2 Hz
    hover_stages: list = field(default_factory=list)   # [{"agl": m, "duration": s}, ...]; empty = one stage (hover_agl, hover_s)
    late_divert_agl: float = 8.0            # PID/MPC: slower final descent allows side-steps down to this AGL
    ppo_guard: str = "monitor"              # off | monitor | fallback (learned-controller runtime guard)
    limits: TouchdownLimits = field(default_factory=TouchdownLimits)
    fault_schedule: list = field(default_factory=list)   # scheduled sensor faults (see fault_schedule.py)
    health_rules: HealthRules = field(default_factory=HealthRules)   # optional recovery + three-sensor rules (off by default)
    health_aware_guidance: bool = False     # L1: isolating a sensor makes guidance more conservative
    degraded_slowdown: float = 0.6          # final-descent rate factor applied per isolated sensor
    navigation: str = "ekf"                 # ekf (one filter) | bank (fault-tolerant: a filter for every sensor combination)
    tuning: dict = field(default_factory=dict)   # flight settings from simulation/touchdown/tuning.py
    custom_environment: bool = False        # use planet/terrain exactly as given; `environment` only picks the look
    preset: str | None = None               # id of the vehicle preset this config was built from (informational)

    @staticmethod
    def from_dict(d: dict) -> "TouchdownConfig":
        cfg = TouchdownConfig()
        sub = {"planet": PlanetConfig, "terrain": TerrainConfig, "lander": LanderParams, "supervisor": SupervisorConfig,
               "lidar": LidarConfig, "site": SiteCriteria, "diversion": DiversionConfig, "ekf": EKFConfig,
               "limits": TouchdownLimits, "health_rules": HealthRules}
        for k, v in (d or {}).items():
            if k in sub and isinstance(v, dict):
                obj = getattr(cfg, k)
                for kk, vv in v.items():
                    if hasattr(obj, kk):
                        setattr(obj, kk, vv)
            elif k == "sensors" and isinstance(v, dict):
                ov = v.get("overrides", {kk: vv for kk, vv in v.items() if kk not in ("laser_altimeter", "velocity_camera", "disabled")})
                cfg.sensors = SensorConfig(overrides=ov, laser_altimeter=bool(v.get("laser_altimeter", False)),
                                           velocity_camera=bool(v.get("velocity_camera", False)),
                                           disabled=list(v.get("disabled") or []))
            elif hasattr(cfg, k):
                setattr(cfg, k, v)
        apply_tuning(cfg)
        apply_sunlight(cfg, (d or {}).get("lidar") or {})
        cfg.terrain.target = list(cfg.target)
        apply_to_lander(cfg)        # airless worlds override gravity, air, wind and crater count (simulation/worlds.py)
        return cfg

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("pid", None); d.pop("mpc", None)
        return d


def make_controller(cfg: TouchdownConfig):
    if cfg.controller == "pid":
        return LanderPIDController(cfg.pid)
    if cfg.controller == "mpc":
        return LanderMPCController(cfg.mpc)
    if cfg.controller == "ppo":
        from autonomy.control.lander_ppo import LanderPPOController
        return LanderPPOController(cfg.ppo_checkpoint, guard=cfg.ppo_guard)
    raise ValueError(f"unknown controller {cfg.controller}")


class TouchdownMission:
    def __init__(self, cfg: TouchdownConfig, fast: bool = False):
        """``fast`` (RL training only): skip lidar scanning, the 10 Hz telemetry log and the 1 Hz prediction
        roll-outs. Physics, sensors, EKF and supervisor are unchanged."""
        self.cfg = cfg
        self.fast = fast
        self.seeds = SeedManager(cfg.seed)
        self.terrain = Terrain(cfg.terrain, self.seeds.stream("terrain"))
        self.atm = Atmosphere(cfg.planet, self.seeds.stream("wind"))
        self.g = cfg.planet.gravity
        q0 = euler_to_quat(*np.radians(cfg.initial_euler_deg))
        self.lander = Lander(cfg.lander, np.array(cfg.initial_position, float), np.array(cfg.initial_velocity, float), q0)
        self.sensors = LanderSensorSuite(cfg.sensors, self.seeds)
        self.dem = OrbitalDEM(self.terrain, self.seeds.stream("dem"))
        rng0 = self.seeds.stream("ekf_init")
        x0 = np.zeros(12)
        x0[0:3] = np.array(cfg.initial_position) + rng0.normal(0, [20, 20, 10])
        x0[3:6] = np.array(cfg.initial_velocity) + rng0.normal(0, 1.0, 3)
        x0[6:9] = np.radians(cfg.initial_euler_deg) + rng0.normal(0, 0.01, 3)
        # the neural network was trained with the single filter, so it keeps using it
        self.bank_nav = cfg.navigation == "bank" and cfg.controller != "ppo" and not fast
        if self.bank_nav:
            cfg.mpc.attitude_model = cfg.mpc.allocation.brake_limit = True
            self.ekf = BankEKF(cfg.ekf, x0, self.g, self.dem, tuple(self.sensors.channels))
        else:
            self.ekf = LanderEKF(cfg.ekf, x0, self.g, dem=self.dem)
        self.controller = make_controller(cfg)
        self.supervisor = TouchdownSupervisor(cfg.supervisor)
        self.hmap = PerceivedHazardMap(cfg.lidar)
        self.assessor = LandingSiteAssessor(cfg.site)
        self.predictor = TouchdownPredictor(self.dem, cfg.lander.max_thrust, cfg.lander.isp, cfg.lander.dry_mass)
        self.planner = DiversionPlanner(cfg.diversion, self.assessor, self.predictor,
                                        {"dry_mass": cfg.lander.dry_mass, "isp": cfg.lander.isp,
                                         "max_thrust": cfg.lander.max_thrust})
        self.state_mgr = StateObservationManager()
        self.audit = DecisionAudit("touchdown")
        self.events: list[dict] = []
        self.telemetry: list[dict] = []
        self.target = np.array([cfg.target[0], cfg.target[1], self.dem.height(*cfg.target)])
        self.original_target = self.target.copy()
        self.t = 0.0
        self.cmd = ActuatorCommand()
        self.ctrl_info: dict = {}
        self.last_gyro = np.zeros(3)
        self.last_accel = np.array([0, 0, self.g])
        self.fuel_meas = cfg.lander.fuel_mass
        self.prediction: dict = {}
        self.reference: list = []
        self.site_status: dict | None = None
        self.diversions = 0
        self.result: dict | None = None
        self._next_ctrl = 0.0
        self._next_perc = 0.0
        self._next_tlm = 0.0
        self._next_pred = 0.0
        self._pending_hazard_event = None
        self._disturb_until = -1.0
        self.wall_time = 0.0
        self.max_est_err = 0.0
        self._target_verified = False
        # classical guidance (not PPO, not RL training): gentle final descent, hover-and-scan, late side-steps
        self.classic = cfg.controller in ("pid", "mpc") and not fast
        self.hovering = False
        self._hover_t0: float | None = None
        self._hover_start = 0.0
        self._hover_key = None
        self._hovered: set = set()          # {(pad key, stage index)}
        self._hover_stage, self._hover_dur = 0, float(cfg.hover_s)
        self._hover_scale = 1.0
        self._approach_shift: float | None = None
        self.guidance_adaptations: list[dict] = []
        self.hover_log: list[dict] = []
        from simulation.touchdown.fault_schedule import FaultScheduler
        self.faults = FaultScheduler(cfg.fault_schedule, set(self.sensors.channels))
        if self.classic:
            ctrl = cfg.pid if cfg.controller == "pid" else cfg.mpc
            self.predictor.k_low, self.predictor.a_prof = ctrl.profile_k_low, ctrl.profile_accel
            cfg.supervisor.min_divert_agl = min(cfg.supervisor.min_divert_agl, cfg.late_divert_agl)
        from autonomy.fault_detection.sensor_health import MONITORED
        chans = tuple(c for c in MONITORED if c not in cfg.sensors.disabled) + (("altimeter_laser",) if cfg.sensors.laser_altimeter else ())
        self.health = None
        if self.bank_nav:
            cams = ("velocity_camera",) if cfg.sensors.velocity_camera else ()
            self.health = BankHealthMonitor(self.ekf, chans + cams)
        elif cfg.sensor_health and not fast:
            self.health = (RobustSensorHealthMonitor(cfg.health_rules, chans) if cfg.health_rules.robust
                           else SensorHealthMonitor(channels=chans))
        self._alt_pair: dict = {}
        self._last_alt = None
        # the bank always uses these responses: without them, a lander with bad navigation can keep changing site
        self._nav_rules = bool(self.health is not None and self.classic
                               and (self.bank_nav or cfg.health_rules.robust and cfg.health_aware_guidance))
        self._height_log: dict[str, deque] = {}
        self._health_started = False
        self._nav_problems: tuple = ()
        self._nav_isolated: tuple = ()
        self._nav_context: tuple = ()
        self._nav_checked = -1e9
        self._nav_reason = "original settings"
        self._nav_fuel: dict = {}
        self._no_safe: set[str] = set()
        self._slow_ok = True
        self._near_unclear = False
        self._holding = False
        self._sideways_reset = False
        self._missing_logged: set[str] = set()
        self._nav_base = self._caution_settings() if self._nav_rules else {}
        self.last_scan: dict | None = None
        self._unsafe_scans, self._last_site_change = 0, -1e9
        self._camera_logged: set[str] = set()
        self.obstacles: list[dict] = []
        self._lidar_base = (cfg.lidar.detect_prob, cfg.lidar.range_noise_base, cfg.lidar.range_noise_per_m, cfg.lidar.max_range)
        self.environment = {"wind_speed": float(np.hypot(*cfg.planet.wind[:2])),
                            "wind_dir_deg": float(np.degrees(np.arctan2(cfg.planet.wind[1], cfg.planet.wind[0]))),
                            "gust_std": cfg.planet.gust_std, "dust": 0.0}
        self.supervisor.transition(Ph.ENTRY if self._agl_true() > cfg.supervisor.ignition_agl else Ph.DESCENT, 0.0,
                                   "mission start")
        self._event("phase", f"Mission start in {self.supervisor.phase.value}")

    # ------------------------------------------------------------------
    def _agl_true(self) -> float:
        p = self.lander.pos
        return float(p[2] - self.cfg.lander.leg_height - self.terrain.height(p[0], p[1]))

    def _event(self, kind: str, message: str, **data):
        self.events.append({"t": round(self.t, 3), "kind": kind, "message": message, **data})

    def estimate(self) -> dict:
        x = self.ekf.x
        return {"p": x[0:3].copy(), "v": x[3:6].copy(), "euler": x[6:9].copy(), "omega": self.last_gyro.copy(),
                "mass": self.cfg.lander.dry_mass + max(self.fuel_meas, 0.0), "fuel": max(self.fuel_meas, 0.0),
                "agl": float(x[2] - self.cfg.lander.leg_height - self.dem.height(x[0], x[1])) - getattr(self.ekf, "map_offset", 0.0),
                "g": self.g,
                "max_thrust": self.cfg.lander.max_thrust,
                "min_thrust": self.cfg.lander.max_thrust * self.cfg.lander.min_throttle,
                "sigma": self.ekf.sigma(), "imu_accel": self.last_accel.copy(), "hover": getattr(self, "hovering", False)}

    # ------------------------------------------------------------------
    def step(self) -> None:
        if self.supervisor.terminal:
            return
        dt = PHYSICS_DT
        if self.faults.entries:
            self.faults.update(self)
        _t0 = time.perf_counter()
        # sensors (truth -> measurements)
        for m in self.sensors.sample(self.t, self.lander, max(self._agl_true(), 0.0)):
            self.state_mgr.update_sensor(m.channel, self.t, m.valid)
            if not m.valid:
                continue
            if m.channel == "imu_accel": self.last_accel = m.value
            elif m.channel == "imu_gyro": self.last_gyro = m.value
            elif m.channel in ("position", "velocimeter", "altimeter", "altimeter_laser"): self._nav_update(m)
            elif m.channel == "velocity_camera": self._nav_update(m) if self.bank_nav else None
            elif m.channel == "attitude": self.ekf.update_attitude(m.value)
            elif m.channel == "fuel": self.fuel_meas = float(m.value[0])
        _t1 = time.perf_counter()
        self.ekf.predict(self.last_accel, self.last_gyro, dt)
        if self.bank_nav:
            for c in self.health.poll(self.t):
                self._sensor_health_event(c)
        _t2 = time.perf_counter()
        self._tick("navigation_updates", _t1 - _t0)
        self._tick("ekf_predict", _t2 - _t1)

        if self.t + 1e-9 >= self._next_ctrl:
            self._next_ctrl += CONTROL_DT
            _tc = time.perf_counter()
            self._control_step()
            self._tick("control", time.perf_counter() - _tc)
        if self.t + 1e-9 >= self._next_perc:
            self._next_perc += PERCEPTION_DT / 2 if self.hovering else PERCEPTION_DT   # 2 Hz scans while hovering
            if not self.fast and self.supervisor.engine_enabled:
                self._update_reach()
            if not self.fast:
                _tp = time.perf_counter()
                self._perception_step()
                self._tick("perception", time.perf_counter() - _tp)
        if self.t >= self._disturb_until:
            self.lander.ext_force = np.zeros(3)

        self.atm.step(dt)
        self.lander.step(self.cmd, dt, self.atm, self.g, self.terrain.height(*self.lander.pos[:2]))
        self.t += dt

        err = float(np.linalg.norm(self.ekf.x[0:3] - self.lander.pos))
        self.max_est_err = max(self.max_est_err, err)
        if self._agl_true() <= 0.0:
            self._touchdown()
        elif self.t > self.cfg.supervisor.max_mission_time:
            self.supervisor.transition(Ph.FAILED, self.t, "mission time exceeded")
            self._finish("timeout")
        if (self.t + 1e-9 >= self._next_tlm or self.supervisor.terminal) and not self.fast:
            self._next_tlm += TELEMETRY_DT
            self.telemetry.append(self.frame())

    def _nav_update(self, m) -> None:
        """Navigation-sensor update routed through the sensor-health monitor. An isolated sensor is still
        observed (dry update) but no longer corrects the estimate."""
        ch, leg = m.channel, self.cfg.lander.leg_height
        z = m.value + leg if ch in ("altimeter", "altimeter_laser") else m.value
        if self.bank_nav:
            self._bank_update(ch, z)
            return
        dry = self.health is not None and self.health.isolated(ch)
        if ch == "position":
            self.ekf.update_position(z, dry=dry, delay=self.sensors.channels["position"].spec.delay_s)
        else:
            {"velocimeter": self.ekf.update_velocity, "altimeter": self.ekf.update_altimeter,
             "altimeter_laser": lambda z, dry: self.ekf.update_altimeter(z, dry=dry, channel="altimeter_laser")}[ch](z, dry=dry)
        # monitoring starts once the filter has converged from its initial uncertainty (the start-up
        # transient legitimately produces one-sided innovations)
        if self.health is None or (not self._health_started and (
                self.t < HEALTH_WARMUP_S or self.ekf.position_sigma_h() > 12.0)):
            return
        self._health_started = self.cfg.health_rules.robust      # the standard monitor keeps checking each time
        inn = self.ekf.last_innovation.get(ch)
        truth = {"altimeter": np.array([self._agl_true() + leg]), "altimeter_laser": np.array([self._agl_true() + leg]),
                 "position": self.lander.pos,
                 "velocimeter": self.lander.vel}[ch]
        changes = self.health.update(self.t, ch, inn["innovation"], inn["S_diag"], z, truth)
        if self._nav_rules:
            self._log_height(ch, z)
        if ch in ("altimeter", "altimeter_laser") and "altimeter_laser" in self.health.cusum:
            ms = self.cfg.ekf.meas_std
            self._alt_pair[ch] = (self.t, float(z[0]), ms.get(ch, ms["altimeter"]) + 0.002 * abs(float(z[0])))
            a, b = self._alt_pair.get("altimeter"), self._alt_pair.get("altimeter_laser")
            if ch == "altimeter_laser" and a and b and abs(a[0] - b[0]) < 0.06:
                self.health.cross_check_altimeters(self.t, a[1], a[2], b[1], b[2])
        if ch == "altimeter":
            self._last_alt = (self.t, float(z[0]), self.cfg.ekf.meas_std["altimeter"] + 0.002 * abs(float(z[0])))
        elif ch == "position" and self._last_alt and self.t - self._last_alt[0] < 0.3:
            gx, gy = self.dem.gradient(z[0], z[1])
            lag = self.sensors.channels["position"].spec.delay_s + (self.t - self._last_alt[0])
            v = self.ekf.x[3:6]
            px, py, pz = z[0] + v[0] * lag, z[1] + v[1] * lag, z[2] + v[2] * lag   # TRN fix brought to the altimeter epoch
            trn_h = float(pz - self.dem.height(px, py))
            trn_sig = float(np.hypot(self.cfg.ekf.meas_std["position"][2], 4.0 * np.hypot(gx, gy)))
            self.health.cross_check(self.t, self._last_alt[1], self._last_alt[2], trn_h, trn_sig)
        if ch == "position" and self.cfg.health_rules.robust:      # also works when the radar is missing
            self._compare_heights(z, *self.dem.gradient(z[0], z[1]))
        for c in changes:
            self._sensor_health_event(c)

    def _bank_update(self, ch: str, z) -> None:
        """Give a reading to the navigation bank. The bank decides whether to trust it."""
        if ch == "position":
            self.ekf.update_position(z, delay=self.sensors.channels["position"].spec.delay_s)
        else:
            {"velocimeter": self.ekf.update_velocity, "velocity_camera": self.ekf.update_velocity_camera,
             "altimeter": self.ekf.update_altimeter,
             "altimeter_laser": lambda v: self.ekf.update_altimeter(v, channel="altimeter_laser")}[ch](z)
        # truth is only for the app's chart
        height = np.array([self._agl_true() + self.cfg.lander.leg_height])
        truth = {"altimeter": height, "altimeter_laser": height, "position": self.lander.pos,
                 "velocimeter": self.lander.vel, "velocity_camera": self.lander.vel[:2]}[ch]
        inn = self.ekf.last_innovation[ch]
        self.health.update(self.t, ch, inn["innovation"], inn["S_diag"], z, truth)
        if self._nav_rules:
            self._log_height(ch, z)

    def _compare_heights(self, z, gx: float, gy: float) -> None:
        """Compare one TRN fix with each fresh altimeter reading, using each reading's own time (onboard data only)."""
        alts = {ch: a for ch, a in self._alt_pair.items() if self.t - a[0] < 0.3}
        if "altimeter_laser" not in alts:         # cross_check() already compares the radar with TRN
            return
        ms, rules = self.cfg.ekf.meas_std, self.cfg.health_rules
        v = self.ekf.x[3:6]
        speed_sigma = float(self.ekf.sigma()[5]) + (rules.recovery_speed_sigma if self.health.recovery else 0.0)
        diffs, variances = {}, {}
        for ch, (t_alt, height, sigma) in alts.items():
            # negative age: the altimeter reading is older than this moment, so move the TRN fix back to its time
            lag = self.sensors.channels["position"].spec.delay_s - (self.t - t_alt)
            p = z + v * lag
            diffs[ch] = height - float(p[2] - self.dem.height(p[0], p[1]))
            variances[ch] = (sigma ** 2 + ms["position"][2] ** 2 + (4.0 * np.hypot(gx, gy)) ** 2
                             + (speed_sigma * lag) ** 2)
        if "altimeter" in alts:
            self.health.compare_heights(self.t, diffs["altimeter"], diffs["altimeter_laser"],
                                        variances["altimeter"], variances["altimeter_laser"])
        else:
            self.health.compare_laser(self.t, diffs["altimeter_laser"], variances["altimeter_laser"])

    def _sensor_health_event(self, c: dict) -> None:
        if c["status"] == "RESOLVED":
            est = self.estimate()
            ev = self.audit.record(
                t=self.t, trigger="height disagreement ended", decision=f"height disagreement resolved: {c['confirmed_by']}",
                evidence=c["comparison"], estimated_state={"p": est["p"], "v": est["v"], "agl": est["agl"]},
                uncertainty={"sigma": est["sigma"][:6]}, expected_outcome={}, safety_status="resolved")
            self._event("sensor_health", f"Height disagreement resolved: {c['confirmed_by']}", decision_id=ev.event_id, **c)
            return
        if c["status"] == "CANNOT_IDENTIFY":          # record it, but don't isolate a sensor by guessing
            est = self.estimate()
            ev = self.audit.record(
                t=self.t, trigger="height sensors disagree", decision="cannot identify the faulty sensor: none isolated",
                evidence=c["comparison"], estimated_state={"p": est["p"], "v": est["v"], "agl": est["agl"]},
                uncertainty={"sigma": est["sigma"][:6]}, expected_outcome={}, safety_status="sensor fault not identified")
            self._event("sensor_health", "CAN'T IDENTIFY: the height sensors disagree, and it isn't clear which one is wrong",
                        decision_id=ev.event_id, **c)
            return
        d = self.sensors.drift.get(c["channel"])
        onset = d["t0"] if d else None
        delay = None if onset is None else round(c["t"] - onset, 2)
        if c["status"] == "SUSPECT":
            measure = "disagreement in sigma" if self.bank_nav else "CUSUM"
            self._event("sensor_health", f"{c['channel']} SUSPECT: innovations leaning {c['direction']} "
                        f"({measure} {c['cusum']:.1f} > {c['threshold']:.0f})", **c)
            return
        est = self.estimate()
        ev = self.audit.record(
            t=self.t, trigger=(f"{c['channel']} disagrees with the other sensors ({c['cusum']:.1f} sigma, limit {c['threshold']:.0f})"
                               if self.bank_nav else
                               f"persistent one-sided {c['channel']} innovations (CUSUM {c['cusum']:.1f} > h={c['threshold']:.0f})"),
            decision=f"isolate {c['channel']} from the navigation filter",
            evidence={"cusum": c["cusum"], "threshold": c["threshold"], "direction": c["direction"],
                      "confirmed_by": c["confirmed_by"], "cross_check_cusum": c.get("cross_check"),
                      "mean_normalised_innovation": self.health.innov_mean[c["channel"]]},
            estimated_state={"p": est["p"], "v": est["v"], "agl": est["agl"]},
            uncertainty={"sigma": est["sigma"][:6]},
            expected_outcome={"navigation": "continues on the remaining sensors"},
            details={"drift_onset_t": onset, "detection_delay_s": delay,
                     "true_bias_at_detection": self.sensors.drift_bias(c["channel"], self.t)},
            safety_status="sensor fault")
        self._event("sensor_health", f"{c['channel'].upper()} {'FAULT' if self.bank_nav else 'DRIFT'} DETECTED at t={c['t']:.1f} s"
                    + (f", {delay:.1f} s after onset" if delay is not None else "") + " — sensor isolated",
                    decision_id=ev.event_id, **c)
        if self.cfg.health_aware_guidance and not self._nav_rules:      # the new rules choose their own response
            self._adapt_guidance(c["channel"])

    def _adapt_guidance(self, channel: str) -> None:
        """L1 - degraded-navigation guidance: with one fewer trusted sensor the estimate is less certain, so the
        lander buys time and margin instead of flying the nominal profile: slower final descent, longer hovers
        (and a re-scan of the current pad), stricter landing-site criteria. Applied once per isolated sensor."""
        if any(a["channel"] == channel for a in self.guidance_adaptations):
            return
        f = float(np.clip(self.cfg.degraded_slowdown, 0.2, 1.0))
        ccfg = getattr(self.controller, "cfg", None)
        before = {"k_low": getattr(ccfg, "profile_k_low", None), "hover_scale": self._hover_scale,
                  "uncertainty_k": self.assessor.c.uncertainty_k, "max_slope_deg": self.assessor.c.max_slope_deg,
                  "max_rock_height": self.assessor.c.max_rock_height}
        if ccfg is not None and hasattr(ccfg, "profile_k_low"):
            ccfg.profile_k_low *= f
            self.predictor.k_low = ccfg.profile_k_low
        self._hover_scale = min(self._hover_scale * 1.5, 3.0)
        if self.hovering:
            self._hover_dur *= 1.5
        key = (round(float(self.target[0]), 1), round(float(self.target[1]), 1))
        self._hovered = {h for h in self._hovered if h[0] != key}          # re-scan the current pad
        sc = self.assessor.c
        sc.uncertainty_k += 1.0
        sc.max_slope_deg = max(sc.max_slope_deg - 2.0, 5.0)
        sc.max_rock_height *= 0.8
        after = {"k_low": getattr(ccfg, "profile_k_low", None), "hover_scale": self._hover_scale,
                 "uncertainty_k": sc.uncertainty_k, "max_slope_deg": sc.max_slope_deg, "max_rock_height": sc.max_rock_height}
        est = self.estimate()
        ev = self.audit.record(
            t=self.t, trigger=f"{channel} isolated: navigation relies on fewer sensors",
            decision="degraded-navigation guidance: slower final descent, longer hover and re-scan, stricter site criteria",
            evidence={"isolated": [k for k, v in self.health.status.items() if v == "ISOLATED"], "before": before},
            estimated_state={"p": est["p"], "v": est["v"], "agl": est["agl"]},
            uncertainty={"sigma": est["sigma"][:6]}, expected_outcome=after, safety_status="sensor fault")
        self.guidance_adaptations.append({"t": round(self.t, 2), "channel": channel, "before": before, "after": after,
                                          "decision_id": ev.event_id})
        self._event("guidance", f"Guidance adapted to the loss of {channel}: final descent x{f:g} slower, hovers x1.5, "
                    f"site margin k={sc.uncertainty_k:g}, slope <= {sc.max_slope_deg:g} deg", decision_id=ev.event_id)

    # ------------------------------------------------------------------ responses to lost navigation (PHASE_1_PLAN.md)
    # Used only with health_rules.robust + health_aware_guidance, for PID and MPC. Onboard data only.
    def _caution_settings(self) -> dict:
        sc = self.assessor.c
        return {"k_low": self.controller.cfg.profile_k_low, "hover_scale": self._hover_scale,
                "uncertainty_k": sc.uncertainty_k, "max_slope_deg": sc.max_slope_deg, "max_rock_height": sc.max_rock_height}

    def _apply_caution_settings(self, s: dict) -> None:
        self.controller.cfg.profile_k_low = self.predictor.k_low = s["k_low"]
        if s["hover_scale"] != self._hover_scale and self.hovering:
            self._hover_dur = float(self.hover_stages()[self._hover_stage]["duration"]) * s["hover_scale"]
        self._hover_scale = s["hover_scale"]
        sc = self.assessor.c
        sc.uncertainty_k, sc.max_slope_deg, sc.max_rock_height = s["uncertainty_k"], s["max_slope_deg"], s["max_rock_height"]

    def _log_height(self, ch: str, z) -> None:
        """Keep recent leg-bottom altitudes for each height sensor, each with its own measurement time."""
        if ch not in ("altimeter", "altimeter_laser", "position"):
            return
        leg = self.cfg.lander.leg_height
        if ch == "position":
            t, alt, keep = self.t - self.sensors.channels["position"].spec.delay_s, float(z[2]) - leg, 2.6
        else:                                       # z includes the leg height
            t, alt, keep = self.t, float(z[0]) - leg + self.dem.height(self.ekf.x[0], self.ekf.x[1]), 1.0
        log = self._height_log.setdefault(ch, deque())
        log.append((t, alt))
        while t - log[0][0] > keep:
            log.popleft()

    def _disputed_heights(self, est: dict) -> dict:
        """Height above ground now from each disputed sensor. A median ignores single bad readings."""
        if not self.health.unclear:
            return {}
        working = self.health.fresh(self.t)
        ground, vz = self.dem.height(est["p"][0], est["p"][1]), float(est["v"][2])
        return {ch: float(np.median([alt + vz * (self.t - t) for t, alt in self._height_log[ch]])) - ground
                for ch in self.health.unclear_sensors if ch in working and self._height_log.get(ch)}

    def _hover_seconds_left(self, est: dict, scale: float) -> float:
        """Rest of the current hover, plus hovers that can still happen. Each is counted once."""
        if not self.cfg.hover_scan:
            return 0.0
        key = (round(float(self.target[0]), 1), round(float(self.target[1]), 1))
        total = 0.0
        for i, s in enumerate(self.hover_stages()):
            duration = float(s["duration"]) * scale
            lowest = s["agl"] - 25.0 if self.cfg.hover_stages else 25.0      # same limits as _hover_step
            if self.hovering and i == self._hover_stage:
                started = self._hover_t0 is not None and key == self._hover_key      # a new site restarts the hover
                total += max(duration - (self.t - self._hover_t0), 0.0) if started else duration
            elif (key, i) not in self._hovered and est["agl"] > lowest:
                total += duration
        return total

    def _fuel_needed(self, est: dict, k_low: float, hover_scale: float, hovers: bool) -> float:
        """Approximate fuel for the rest of the landing [kg], before the 10 % extra. inf = it can't be completed."""
        heights = self._disputed_heights(est)
        agl = max([est["agl"], *heights.values()])              # enough descent distance if the higher one is right
        p = np.array(est["p"], float)
        p[2] = self.dem.height(p[0], p[1]) + max(agl, 0.0)
        target = p if "sideways_lost" in self._nav_problems else self.target
        horizon = max(400.0, self.cfg.supervisor.max_mission_time - self.t)
        old = self.predictor.k_low
        self.predictor.k_low = k_low
        try:
            pred = self.predictor.predict(np.r_[p, est["v"]], horizon_s=horizon, target=target, fuel=est["fuel"], gravity=self.g)
        finally:
            self.predictor.k_low = old
        if pred["fuel_exhausted"] or pred["time_to_go"] >= horizon:
            return float("inf")
        seconds = self._hover_seconds_left(est, hover_scale) if hovers else 0.0
        if heights:                                             # braking for the lower one, then a slow descent
            seconds += (agl - max(min(heights.values()), 0.0)) / TOUCHDOWN_SPEED
        return float(pred["fuel_used"] + est["mass"] * self.g * seconds / (self.cfg.lander.isp * G0))

    def _report_no_safe(self, kind: str, message: str) -> None:
        if kind in self._no_safe:
            return
        self._no_safe.add(kind)
        est = self.estimate()
        ev = self.audit.record(t=self.t, trigger=message, decision="no safe option found: continue with the current response",
                               evidence={"problems": list(self._nav_problems), "fuel": self._nav_fuel, "site": self.site_status},
                               estimated_state={"p": est["p"], "v": est["v"], "agl": est["agl"], "fuel": est["fuel"]},
                               uncertainty={"sigma": est["sigma"][:6]}, expected_outcome={}, safety_status="no safe option found")
        self._event("guidance", f"NO SAFE OPTION FOUND: {message}", decision_id=ev.event_id)

    def _update_navigation_response(self, est: dict) -> None:
        """Choose one response for the active problems. It always starts from the original settings."""
        h = self.health
        problems = tuple(h.problems())
        isolated = tuple(sorted(ch for ch, s in h.status.items() if s == "ISOLATED"))
        if not self.bank_nav:                       # the bank already handles unclear sensors itself
            self.ekf.noise_scale = {ch: UNCLEAR_NOISE for ch in h.unclear_sensors}      # set, never multiplied again
        if "heights_unclear" not in problems:
            self._near_unclear = False
        elif not self._near_unclear:
            heights = self._disputed_heights(est)
            self._near_unclear = bool(heights) and min(heights.values()) <= NEAR_LANDING_AGL
        for ch in h.missing(self.t):
            if ch not in self._missing_logged:
                self._missing_logged.add(ch)
                self._event("sensor_health", f"{ch} has stopped reporting (recorded only: dropouts have no response)")
        speed_ok = (h.status.get("velocimeter") == "OK"
                    and self.t - h.seen.get("velocimeter", -1e9) <= FRESH_S["velocimeter"])
        changed = (problems, isolated) != (self._nav_problems, self._nav_isolated)
        context = (round(float(self.target[0]), 1), round(float(self.target[1]), 1), self.hovering,
                   self._near_unclear, speed_ok)
        if not changed and (not problems or context == self._nav_context or self.t - self._nav_checked < 2.0):
            return
        if problems != self._nav_problems:
            self._slow_ok = True                    # otherwise a rejected slow-down can't come back (no switching)
        self._nav_problems, self._nav_isolated = problems, isolated
        self._nav_context, self._nav_checked = context, self.t

        base, new, self._nav_fuel = self._nav_base, dict(self._nav_base), {}
        before = self._caution_settings()
        if not problems:
            reason = "all height sensors agree again: original settings restored"
            self._no_safe.clear()
        else:
            new.update(uncertainty_k=base["uncertainty_k"] + 1.0, max_slope_deg=max(base["max_slope_deg"] - 2.0, 5.0),
                       max_rock_height=base["max_rock_height"] * 0.8)
            hovers = not ("sideways_lost" in problems or self._near_unclear)
            slow = {"k_low": base["k_low"] * SLOW_DESCENT, "hover_scale": base["hover_scale"] * LONGER_HOVER}
            reserve = self.cfg.diversion.fuel_reserve_kg
            budget = est["fuel"] - reserve

            def need(s: dict) -> float:
                return FUEL_EXTRA * self._fuel_needed(est, s["k_low"], s["hover_scale"], hovers)

            may_slow = speed_ok and "speed_lost" not in problems
            needed = need(slow) if may_slow and self._slow_ok else None
            if needed is not None and needed <= budget:
                new.update(slow)
                reason = "one cautious step: slower final descent and longer hovers, with stricter site rules"
            else:
                self._slow_ok = False
                tried, needed = needed, need(base)
                reason = {"sideways_lost": "sideways navigation lost: no hovering, site changes or extra slowing",
                          "speed_lost": "speed sensor lost: stricter site rules, but no extra slowing or hovering"}.get(
                    "sideways_lost" if "sideways_lost" in problems else "speed_lost" if "speed_lost" in problems else "",
                    "stricter site rules only: " + ("the slower descent needs too much fuel" if tried is not None or may_slow
                                                    else "the speed sensor can't be used for a slower descent"))
            if self._near_unclear:
                reason += "; braking for the lower disputed height without hovering"
            finite = bool(np.isfinite(needed))
            fits = finite and needed <= budget
            self._nav_fuel = {"needed_kg": round(needed, 1) if finite else None, "available_kg": round(est["fuel"], 1),
                              "reserve_kg": reserve, "fits": fits}
            if fits:
                self._no_safe.discard("fuel")
        self._nav_reason = reason
        if new != before:
            self._apply_caution_settings(new)
        if changed or new != before:
            ev = self.audit.record(
                t=self.t, trigger=f"navigation state: {h.nav_state()}", decision=reason,
                evidence={"problems": list(problems), "isolated": list(isolated), "before": before, "fuel": self._nav_fuel,
                          "comparison": h.evidence()},
                estimated_state={"p": est["p"], "v": est["v"], "agl": est["agl"]},
                uncertainty={"sigma": est["sigma"][:6]}, expected_outcome=new,
                safety_status="nominal" if not problems else "sensor fault")
            self.guidance_adaptations.append({
                "t": round(self.t, 2), "channel": ", ".join(isolated) or "height sensors", "before": before, "after": new,
                "state": h.nav_state(), "problems": list(problems), "reason": reason, "fuel": self._nav_fuel,
                "decision_id": ev.event_id})
            self._event("guidance", f"Navigation {h.nav_state().replace('_', ' ')}: {reason}", decision_id=ev.event_id)
        if self._nav_fuel and not self._nav_fuel["fits"]:
            self._report_no_safe("fuel", "fuel limited: the estimate doesn't keep the reserve")

    def _skip_hover(self) -> bool:
        """Sideways navigation lost, or height unclear near landing: don't hover, and stop a current hover."""
        if not ("sideways_lost" in self._nav_problems or self._near_unclear):
            return False
        self._approach_shift = None
        if self.hovering:
            self.hovering = False
            self._hovered.add((self._hover_key, self._hover_stage))
            self._event("hover", "Hover stopped: hovering isn't safe with the current navigation problem")
        return True

    def _hold_sideways(self, est: dict) -> bool:
        """Speed sensor lost, last 8 m: stay put if that is still inside the landing area that was checked as safe."""
        site = self.site_status or {}
        if est["agl"] > HOLD_SIDEWAYS_AGL or not site.get("safe") or not site.get("covered"):
            self._holding = False
            return False
        # the checked margin must cover both the distance from the site and the position uncertainty
        limit = float(site.get("margin_m") or 0.0) - self.ekf.position_sigma_h()
        offset = float(np.hypot(*(np.asarray(est["p"][:2]) - self.target[:2])))
        self._holding = offset <= limit * (1.0 if self._holding else 0.8)      # a gap, so it doesn't switch back and forth
        return self._holding

    def _navigation_guidance(self, est: dict) -> tuple[dict, np.ndarray]:
        """Estimate and target for the controller only. Phases, scans and landing detection don't use these."""
        target = self.target
        if self._near_unclear:
            heights = self._disputed_heights(est)
            if heights:                             # brake for the lower one; the engine stays on until real contact
                est = {**est, "agl": min(est["agl"], max(min(heights.values()), 0.0))}
                target = np.array([target[0], target[1], est["p"][2] - est["agl"]])      # MPC also uses this height
        lost = "sideways_lost" in self._nav_problems
        if lost and not self._sideways_reset:
            self._sideways_reset = True
            if hasattr(self.controller, "pid_h"):
                self.controller.pid_h.reset()
            else:
                self.controller.reset()             # MPC: drop the old plan
        # Aim for zero sideways speed where it is. This also stops a false site distance from slowing the descent.
        if lost or ("speed_lost" in self._nav_problems and self._hold_sideways(est)):
            x, y = float(est["p"][0]), float(est["p"][1])
            target = np.array([x, y, self.dem.height(x, y)])
        return est, target

    def navigation_status(self) -> dict | None:
        if not self._nav_rules:
            return None
        return {"state": self.health.nav_state(), "problems": self.health.problems(), "response": self._nav_reason,
                "no_safe_option": sorted(self._no_safe), "noise_scale": dict(self.ekf.noise_scale), "fuel": dict(self._nav_fuel),
                "disputed_heights_m": {c: round(v, 1) for c, v in self._disputed_heights(self.estimate()).items()},
                "braking_for_lower_height": self._near_unclear, "holding_sideways": self._holding,
                "missing": self.health.missing(self.t)}

    def inject_drift(self, channel: str, rate: float, axis: int | None = None) -> dict:
        d = self.sensors.set_drift(channel, rate, self.t, axis)
        self._event("injection", f"Slow drift injected on {channel}: {rate:+.2f} units/s from t={self.t:.1f} s "
                                 "(readings stay valid and noisy — nothing looks broken)")
        return {"channel": channel, **d}

    def _control_step(self):
        sup = self.supervisor
        est = self.estimate()
        self.state_mgr.update_estimate(TimestampedEstimate(self.t, self.ekf.x.copy(), self.ekf.P.copy(), LABELS))
        if sup.phase == Ph.ENTRY:
            if est["agl"] <= self.cfg.supervisor.ignition_agl:
                sup.transition(Ph.DESCENT, self.t, f"estimated AGL {est['agl']:.0f} m <= ignition altitude")
                self._event("phase", "Powered descent initiated")
        elif sup.phase == Ph.DESCENT and est["agl"] <= self.cfg.supervisor.approach_agl:
            sup.transition(Ph.LANDING_APPROACH, self.t, f"estimated AGL {est['agl']:.0f} m <= approach altitude")
            self._event("phase", "Landing approach")
        hover_phases = (Ph.LANDING_APPROACH, Ph.SITE_ASSESSMENT, Ph.DIVERSION) + ((Ph.DESCENT,) if self.cfg.hover_stages else ())
        skip_hover = False
        if self._nav_rules:
            self._update_navigation_response(est)
            skip_hover = self._skip_hover()
            est["hover"] = self.hovering
        if self.classic and self.cfg.hover_scan and not skip_hover and sup.phase in hover_phases:
            self._approach_shift = None
            self._hover_step(est)
            est["hover"] = self.hovering
            if not self.hovering and self._approach_shift is not None:
                est = {**est, "agl": est["agl"] - self._approach_shift}     # descend onto the stage altitude
        if sup.engine_enabled:
            g_est, g_target = self._navigation_guidance(est) if self._nav_rules else (est, self.target)
            self.cmd, self.ctrl_info = self.controller.compute(g_est, g_target, CONTROL_DT, self.cfg.lander)
            ge = getattr(self.controller, "guard_event", None)
            if ge and not getattr(self, "_guard_logged", False):
                self._guard_logged = True
                self.guard_flag = {**ge, "mission_t": round(self.t, 2)}
                self.audit.record(t=self.t, trigger="learned controller outside its experience: " + "; ".join(ge["reasons"]),
                                  decision=ge["action"], evidence={k: ge[k] for k in ("z_max", "z_input", "disagreement")},
                                  estimated_state={"p": est["p"], "v": est["v"], "agl": est["agl"]},
                                  uncertainty={"sigma": est["sigma"][:6]}, expected_outcome={"controller_in_charge": "pid" if ge["mode"] == "fallback" else "ppo"},
                                  safety_status="policy out of distribution")
                self._event("guard", f"PPO GUARD at t={self.t:.1f} s: " + "; ".join(ge["reasons"]) + f" → {ge['action']}")
        else:
            # coast: engine off, RCS holds vertical attitude
            from autonomy.control.lander_allocation import AllocationConfig, allocate
            c, info = allocate(np.array([0, 0, self.g]), est["euler"], est["omega"], est["mass"], self.cfg.lander,
                               AllocationConfig())
            self.cmd = ActuatorCommand(0.0, np.zeros(2), c.torque)
            self.ctrl_info = {"coast": True, **info}
        if self.t + 1e-9 >= self._next_pred and not self.fast:
            self._next_pred += 1.0
            self.prediction = self.predictor.predict(np.r_[est["p"], est["v"]], target=self.target, fuel=est["fuel"],
                                                     gravity=self.g)
            self.reference = self._reference(est)

    def _hover_step(self, est) -> None:
        """Hover-and-scan over each pad: arrest the descent, hold for hover_s seconds once stable while the lidar
        scans at 2 Hz, then commit to the final descent. A diversion during the hover restarts it over the new pad."""
        key = (round(float(self.target[0]), 1), round(float(self.target[1]), 1))
        agl = est["agl"]
        if not self.hovering:
            # the stage whose band we are in: the lowest stage altitude still at or above the current AGL.
            # With explicit stages the guidance flies its normal descent profile relative to the next pending stage
            # (see _control_step), arriving at ~v_td just as it reaches the stage altitude, then holds there.
            stages = self.hover_stages()
            tol = 3.0 if self.cfg.hover_stages else 0.0
            # explicit stages are also "passed" once well below them (a pad picked after a divert lower down
            # is not hovered at an altitude that belongs to a higher stage)
            band = [i for i, s in enumerate(stages) if agl <= s["agl"] + tol
                    and not (self.cfg.hover_stages and agl < s["agl"] - 25.0)]
            if self.cfg.hover_stages:
                above = [s["agl"] for i, s in enumerate(stages) if (key, i) not in self._hovered and s["agl"] + tol < agl]
                self._approach_shift = max(above) if above else None
            if band and 25.0 < agl:
                i = band[-1]
                if (key, i) not in self._hovered:
                    self.hovering, self._hover_key, self._hover_t0, self._hover_start = True, key, None, self.t
                    self._hover_stage, self._hover_dur = i, float(stages[i]["duration"]) * self._hover_scale
                    self._event("hover", f"HOVER & SCAN: arresting the descent at {agl:.0f} m above the pad to scan it"
                                + (f" (stage {i + 1}/{len(stages)})" if len(stages) > 1 else ""))
            return
        if key != self._hover_key:                          # diverted while hovering: scan the new pad
            self._hovered.add((self._hover_key, self._hover_stage))
            self._hover_key, self._hover_t0 = key, None
            self._event("hover", f"Re-centring the hover over the new pad ({key[0]:.0f}, {key[1]:.0f})")
        if self._hover_t0 is None and abs(est["v"][2]) < 0.6:
            self._hover_t0 = self.t
            self._event("hover", f"Hovering at {agl:.0f} m — lidar scanning the pad and surroundings for {self._hover_dur:.0f} s")
        done = self._hover_t0 is not None and self.t - self._hover_t0 >= self._hover_dur
        if done or self.t - self._hover_start > max(30.0, self._hover_dur + 15.0) or agl < 20.0:
            self.hovering = False
            self._hovered.add((key, self._hover_stage))
            ss = self.site_status or {}
            self.hover_log.append({"t0": round(self._hover_start, 1), "t1": round(self.t, 1), "pad": list(key),
                                   "agl": round(agl, 1), "scans": self.hmap.scans, "pad_safe": ss.get("safe")})
            self._event("hover", f"Scan complete after {self.t - self._hover_start:.1f} s: pad "
                        + ("clear — final descent" if ss.get("safe") else "NOT clear — re-planning" if ss.get("covered") else "unsensed — continuing"))

    def hover_stages(self) -> list[dict]:
        st = self.cfg.hover_stages or [{"agl": self.cfg.hover_agl, "duration": self.cfg.hover_s}]
        return sorted(({"agl": float(s["agl"]), "duration": float(s["duration"])} for s in st), key=lambda s: -s["agl"])

    def _reference(self, est) -> list:
        p = est["p"].copy(); pts = [p.tolist()]
        for _ in range(60):
            agl = p[2] - self.cfg.lander.leg_height - self.dem.height(p[0], p[1])
            if agl <= 0: break
            p = p + desired_velocity(p, self.target, agl) * 1.0
            pts.append(p.tolist())
        return pts

    def _tick(self, name: str, dt_s: float) -> None:
        """Accumulate wall-clock compute time per autonomy module (for the onboard compute budget)."""
        tm = self.__dict__.setdefault("timing", {})
        r = tm.setdefault(name, [0.0, 0, 0.0])
        r[0] += dt_s; r[1] += 1; r[2] = max(r[2], dt_s)

    def compute_timing(self) -> dict:
        """Per module: calls, mean and max milliseconds per call, and share of simulated real time used."""
        sim_t = max(self.t, 1e-9)
        return {k: {"calls": n, "mean_ms": round(1e3 * tot / max(n, 1), 4), "max_ms": round(1e3 * mx, 3),
                    "cpu_fraction_of_realtime": round(tot / sim_t, 5)}
                for k, (tot, n, mx) in getattr(self, "timing", {}).items()}

    def _update_reach(self) -> None:
        """Reachable landing footprint from the current estimate (telemetry only; does not steer anything)."""
        from autonomy.prediction.reachability import reachable_footprint
        est = self.estimate()
        try:
            pred = self.predictor.predict(np.r_[est["p"], est["v"]], target=np.r_[self.target[:2], 0.0],
                                          fuel=est["fuel"], gravity=self.g)
            t_go = float(pred["time_to_go"])
        except Exception:  # noqa: BLE001 - prediction is advisory
            t_go = est["agl"] / max(abs(float(est["v"][2])), 1.0)
        dc = self.cfg.diversion
        a_lat = self.g * np.tan(np.radians(dc.tilt_max_deg)) * dc.lateral_accel_margin
        self.reach = reachable_footprint(est["p"], est["v"], est["fuel"], self.cfg.lander.dry_mass, self.cfg.lander.isp,
                                         self.g, t_go, a_lat, dc.fuel_reserve_kg)

    def _perception_step(self):
        sup = self.supervisor
        est = self.estimate()
        agl = est["agl"]
        sc = self.cfg.supervisor
        if agl > sc.assessment_agl or sup.phase in (Ph.ENTRY, Ph.DESCENT) or sup.terminal:
            return
        scan = self.hmap.scan(self.terrain, self.lander.pos, est["p"], max(self._agl_true(), 1.0), self.target,
                              self.seeds.stream("lidar"))
        sigma_h = self.ekf.position_sigma_h()
        a = self.assessor.assess(self.target[0], self.target[1], self.hmap, sigma_h)
        self.site_status = a.to_dict()
        self.last_scan = scan
        # after the first safe verdict the lidar keeps re-scanning the target every second (continuous monitoring)
        # without toggling the phase; a later hazard re-enters SITE ASSESSMENT through _divert
        if sup.phase == Ph.LANDING_APPROACH and not self._target_verified:
            sup.transition(Ph.SITE_ASSESSMENT, self.t, "terrain sensing within range")
            self._event("assessment", "Landing-site assessment started", scan=scan)
        if a.verdict is not None and sup.phase in (Ph.SITE_ASSESSMENT, Ph.DIVERSION, Ph.LANDING_APPROACH):
            if not a.safe:
                self._camera_decision(est, a, sigma_h)
                return
            self._unsafe_scans = 0
        if sup.phase in (Ph.SITE_ASSESSMENT, Ph.DIVERSION, Ph.LANDING_APPROACH) and a.covered:
            if a.safe:
                if sup.phase == Ph.SITE_ASSESSMENT and self.hmap.scans >= 2:
                    sup.transition(Ph.LANDING_APPROACH if self.diversions == 0 else Ph.DIVERSION, self.t,
                                   "target assessed safe")
                    self._event("assessment", "Target assessed safe — continuous lidar monitoring", site=a.to_dict())
                    self._target_verified = True
                return
            if self._nav_rules and "sideways_lost" in self._nav_problems:
                # the map and position don't line up, so a new site can't be trusted; report the hazard instead
                self._report_no_safe("hazard", "a hazard was found, but no new site can be trusted without sideways navigation")
                return
            if not self.cfg.enable_diversion or agl < sc.min_divert_agl:
                return
            self._divert(est, a, sigma_h)

    def _camera_decision(self, est, a, sigma_h) -> None:
        """Camera evidence: change site only for a good reason, and normally only to a SAFE site.

        UNSAFE: act after 2 scans, or at once if there's a rock or the lander is low. It only uses ABORT when low.
        UNCERTAIN: keep scanning until CAMERA_DECIDE_AGL, then look for a SAFE site. If there isn't one, stay on this site,
        because nothing shows that it's dangerous, and record why. It never causes an ABORT by itself.
        """
        agl, sc = est["agl"], self.cfg.supervisor
        low = agl < CAMERA_URGENT_AGL
        self._unsafe_scans = self._unsafe_scans + 1 if a.verdict == "UNSAFE" else 0
        if self._nav_rules and "sideways_lost" in self._nav_problems:
            if a.verdict == "UNSAFE":
                self._report_no_safe("hazard", "a hazard was found, but no new site can be trusted without sideways navigation")
            return
        if not self.cfg.enable_diversion or agl < sc.min_divert_agl:
            return
        if a.verdict == "UNSAFE":
            if not (a.rock_evidence or low or self._unsafe_scans >= 2):
                return
        elif agl > CAMERA_DECIDE_AGL or self.hovering:
            return
        if not low and self.t - self._last_site_change < CAMERA_MIN_WAIT_S:
            return
        plan = self.planner.plan(est, self.target, self.hmap, sigma_h, self.g)
        if plan["selected"] or (a.verdict == "UNSAFE" and low and self.supervisor.phase != Ph.ABORT):
            self._last_site_change, self._unsafe_scans = self.t, 0
            self._divert(est, a, sigma_h, plan)
            return
        kind = f"camera {a.verdict} {self.target[0]:.0f},{self.target[1]:.0f}"
        if kind not in self._camera_logged:
            self._camera_logged.add(kind)
            text = ("no safe site confirmed yet, so keep scanning" if a.verdict == "UNSAFE" else
                    "no safe site confirmed: stay on this one, because nothing shows that it's dangerous")
            ev = self.audit.record(
                t=self.t, trigger=f"camera result for the landing site: {a.verdict}", decision=text,
                evidence={"hazard_assessment": a.to_dict(), "scans": self.hmap.scans, "candidates_safe": plan["candidates_safe"]},
                estimated_state={"p": est["p"], "v": est["v"], "agl": agl, "fuel": est["fuel"]},
                uncertainty={"sigma_pos_h": sigma_h}, expected_outcome={}, safety_status="landing site not confirmed safe")
            self._event("assessment", f"Landing site is {a.verdict}: {text}", decision_id=ev.event_id, site=a.to_dict())

    def _divert(self, est, assessment, sigma_h, plan=None):
        sup = self.supervisor
        if sup.phase != Ph.SITE_ASSESSMENT:
            sup.transition(Ph.SITE_ASSESSMENT, self.t, "hazard detected at target")
        t0 = time.perf_counter()
        plan = plan or self.planner.plan(est, self.target, self.hmap, sigma_h, self.g)
        plan_ms = 1000 * (time.perf_counter() - t0)
        ev = self.audit.record(
            t=self.t, trigger="landing-site hazard detected",
            decision="divert" if plan["selected"] else "abort",
            evidence={"hazard_assessment": assessment.to_dict(), "lidar_scans": self.hmap.scans,
                      "rocks_perceived": len(self.hmap.rocks)},
            estimated_state={"p": est["p"], "v": est["v"], "agl": est["agl"], "fuel": est["fuel"]},
            uncertainty={"sigma_pos_h": sigma_h, "sigma": est["sigma"][:6]},
            expected_outcome=plan["selected"]["predicted"] if plan["selected"] else {},
            details={"alternatives": plan["evaluated"], "candidates_safe": plan["candidates_safe"],
                     "candidates_total": plan["candidates_total"], "planning_ms": plan_ms,
                     "previous_target": self.target.tolist()},
            safety_status="hazard")
        if plan["selected"]:
            sel = plan["selected"]
            self.target = np.array([sel["x"], sel["y"], self.dem.height(sel["x"], sel["y"])])
            self.diversions += 1
            sup.transition(Ph.DIVERSION, self.t, f"diverting to ({sel['x']:.0f}, {sel['y']:.0f})")
            self._event("diversion", f"Diverting {np.hypot(*(self.target[:2]-est['p'][:2])):.0f} m to safer site",
                        decision_id=ev.event_id, target=self.target.tolist())
        else:
            lb = self.planner.least_bad(est, self.target, self.hmap, sigma_h)
            if lb:
                self.target = np.array([lb["x"], lb["y"], self.dem.height(lb["x"], lb["y"])])
            sup.transition(Ph.ABORT, self.t, "no planned diversion feasible: emergency side-step")
            self._event("abort", ("Late hazard: emergency side-step to the least-hazardous reachable point "
                                  f"({self.target[0]:.0f}, {self.target[1]:.0f})") if lb else
                        "No feasible site: landing at the least-hazardous reachable point", decision_id=ev.event_id)
        self._pending_hazard_event = ev.event_id

    def _touchdown(self):
        L = self.lander
        p = L.pos
        vz, vh = float(L.vel[2]), float(np.hypot(L.vel[0], L.vel[1]))
        tilt = L.tilt_deg()
        slope = self.terrain.slope_at(p[0], p[1], self.cfg.lander.footprint_radius)
        rocks = self.terrain.rocks_near(p[0], p[1], self.cfg.lander.footprint_radius)
        max_rock = float(rocks[:, 3].max()) if len(rocks) else 0.0
        lim = self.cfg.limits
        checks = {"vertical_speed_ok": abs(vz) <= lim.max_vertical_speed, "horizontal_speed_ok": vh <= lim.max_horizontal_speed,
                  "tilt_ok": tilt <= lim.max_tilt_deg, "slope_ok": slope <= lim.max_slope_deg,
                  "rock_clearance_ok": max_rock <= lim.max_rock_height}
        ok = all(checks.values())
        if self.supervisor.phase != Ph.TOUCHDOWN:
            self.supervisor.transition(Ph.TOUCHDOWN, self.t, "footpad contact")
        self._event("touchdown", f"Contact: vz={vz:.2f} m/s, vh={vh:.2f} m/s, tilt={tilt:.1f}°")
        aborted = any(h["to"] == Ph.ABORT.value for h in self.supervisor.history)
        self.supervisor.transition(Ph.MISSION_COMPLETE if ok else Ph.FAILED, self.t,
                                   "touchdown within limits" if ok else "touchdown limits violated: " +
                                   ", ".join(k for k, v in checks.items() if not v))
        result = {"touchdown_position": p.tolist(), "vertical_speed": vz, "horizontal_speed": vh, "tilt_deg": tilt,
                  "site_slope_deg": slope, "max_rock_height_under_footprint": max_rock, "checks": checks,
                  "aborted": aborted}
        if self._pending_hazard_event:
            self.audit.resolve(self._pending_hazard_event, {"landed_safely": ok, **result,
                                                            "error_to_selected_site_m": float(np.hypot(*(p[:2] - self.target[:2])))})
        self._finish("landed" if ok else "crash", result)

    def _finish(self, outcome: str, touchdown: dict | None = None):
        L = self.lander
        p = L.pos
        self.result = {
            "outcome": outcome, "success": outcome == "landed", "phase": self.supervisor.phase.value,
            "controller": self.cfg.controller, "seed": self.cfg.seed, "mission_time_s": round(self.t, 2),
            "fuel_used_kg": L.fuel_used, "fuel_remaining_kg": L.fuel,
            "landing_error_m": float(np.hypot(*(p[:2] - self.target[:2]))),
            "distance_from_original_target_m": float(np.hypot(*(p[:2] - self.original_target[:2]))),
            "final_target": self.target.tolist(), "original_target": self.original_target.tolist(),
            "diversions": self.diversions, "max_position_estimation_error_m": self.max_est_err,
            "final_position_estimation_error_m": float(np.linalg.norm(self.ekf.x[0:3] - p)),
            "ekf_rejected_measurements": self.ekf.rejected, "phase_history": self.supervisor.history,
            "touchdown": touchdown,
            "sensor_faults": {ch: {**d, "final_bias": self.sensors.drift_bias(ch, self.t),
                                   **((self.health.first.get(ch) or {}) if self.health else {}),
                                   "detection_delay_s": (round(self.health.first[ch]["isolated"] - d["t0"], 2)
                                                         if self.health and "isolated" in self.health.first.get(ch, {}) else None)}
                              for ch, d in self.sensors.drift.items()},
            "false_alarms": [ch for ch, f in (self.health.first.items() if self.health else []) if ch not in self.sensors.drift],
            "ppo_guard": getattr(self, "guard_flag", None),
            "scheduled_faults": self.faults.snapshot() if getattr(self, "faults", None) else [],
            "compute_timing": self.compute_timing(),
            "hover_scans": getattr(self, "hover_log", []), "obstacles": getattr(self, "obstacles", []),
        }

    # ------------------------------------------------------------------
    def frame(self) -> dict:
        L = self.lander
        x = self.ekf.x
        truth_e = L.euler()
        return {
            "t": round(self.t, 3), "phase": self.supervisor.phase.value,
            "truth": {"position": L.pos.tolist(), "velocity": L.vel.tolist(), "euler": truth_e.tolist(),
                      "omega": L.omega.tolist(), "fuel": L.fuel, "mass": L.mass, "agl": self._agl_true(),
                      "acceleration": L.last_accel.tolist(), "tilt_deg": L.tilt_deg()},
            "estimate": {"position": x[0:3].tolist(), "velocity": x[3:6].tolist(), "euler": x[6:9].tolist(),
                         "accel_bias": x[9:12].tolist(), "sigma": self.ekf.sigma().tolist(),
                         "agl": self.estimate()["agl"]},
            "error": {"position": (x[0:3] - L.pos).tolist(), "velocity": (x[3:6] - L.vel).tolist(),
                      "euler": (x[6:9] - truth_e).tolist()},
            "actuators": {"throttle": L.throttle, "lateral": L.lateral.tolist(), "torque": L.torque.tolist()},
            "command": self.cmd.to_dict(),
            "controller": {k: v for k, v in self.ctrl_info.items() if k in ("v_des", "a_cmd", "tilt_cmd_deg", "mpc", "att_error_deg", "ppo")},
            "target": self.target.tolist(),
            "predicted_touchdown": self.prediction.get("touchdown_point"),
            "innovations": {k: {"nis": v["nis"], "accepted": v["accepted"]} for k, v in self.ekf.last_innovation.items()},
        }

    def snapshot(self, include_paths: bool = True) -> dict:
        snap = {"module": "touchdown", "t": round(self.t, 3), "phase": self.supervisor.phase.value,
                "frame": self.telemetry[-1] if self.telemetry else self.frame(),
                "site_status": self.site_status, "diversions": self.diversions, "result": self.result,
                "events": self.events[-30:], "environment": {**self.environment, "name": self.cfg.environment,
                                                              "airless": self.cfg.planet.rho0 <= 0.0},
                "original_target": self.original_target.tolist(), "obstacles": self.obstacles,
                "drift": {k: {**v, "bias_now": round(self.sensors.drift_bias(k, self.t), 3)} for k, v in self.sensors.drift.items()},
                "hover": {"active": self.hovering, "stable_for": round(self.t - self._hover_t0, 1) if (self.hovering and self._hover_t0) else 0.0,
                          "duration": getattr(self, "_hover_dur", self.cfg.hover_s), "stages": self.hover_stages(),
                          "stage": getattr(self, "_hover_stage", None), "log": self.hover_log, "enabled": self.classic and self.cfg.hover_scan},
                "sensor_health": self.health.snapshot() if self.health else None,
                "reachable": getattr(self, "reach", None),
                "guidance_adaptations": getattr(self, "guidance_adaptations", []),
                "navigation": self.navigation_status(),
                "compute_timing": self.compute_timing()}
        tx, ty = self.target[:2]
        reg = self.hmap.scan_regions[-1] if self.hmap.scan_regions else None
        snap["perception"] = {
            "scans": self.hmap.scans, "region": reg, "last_scan": self.last_scan,
            "rocks": [[round(r[0], 1), round(r[1], 1), round(r[3], 2)] for r in self.hmap.rocks
                      if (r[0] - tx) ** 2 + (r[1] - ty) ** 2 < 120 ** 2][:400],
            "hazard_limit_m": self.cfg.site.max_rock_height,
            "assessment_agl": self.cfg.supervisor.assessment_agl, "min_divert_agl": self.cfg.supervisor.min_divert_agl}
        if include_paths:
            snap["predicted_trajectory"] = self.prediction.get("trajectory", [])[::2]
            snap["desired_trajectory"] = self.reference
            if hasattr(self.controller, "predicted_trajectory"):
                snap["mpc_prediction"] = self.controller.predicted_trajectory()
            snap["actual_trajectory"] = [f["truth"]["position"] for f in self.telemetry[::5]]
            snap["estimated_trajectory"] = [f["estimate"]["position"] for f in self.telemetry[::5]]
        return snap

    def scene(self) -> dict:
        """Static scene for visualisation (true terrain grid, rocks, craters) + perceived hazard map."""
        rocks = self.terrain.rock_array()
        big = rocks[rocks[:, 3] > 0.3] if len(rocks) else rocks
        T = self.terrain
        cx, cy = self.original_target[:2]
        i0 = int(np.clip((cx - 260 - T.origin) / T.res, 0, T.n - 1)); i1 = int(np.clip((cx + 260 - T.origin) / T.res, 0, T.n - 1))
        j0 = int(np.clip((cy - 260 - T.origin) / T.res, 0, T.n - 1)); j1 = int(np.clip((cy + 260 - T.origin) / T.res, 0, T.n - 1))
        detail = {"x0": T.origin + i0 * T.res, "y0": T.origin + j0 * T.res, "resolution_m": T.res,
                  "heights": np.round(T.heights[i0:i1 + 1, j0:j1 + 1], 2).tolist(),
                  "slope_deg": np.round(T.slope_deg[i0:i1 + 1, j0:j1 + 1], 1).tolist()}
        return {"terrain": self.terrain.downsampled(5), "detail": detail, "rocks": np.round(big, 2).tolist(),
                "craters": self.terrain.craters, "original_target": self.original_target.tolist(),
                "perceived": self.hmap.to_dict()}

    # -- interventions ---------------------------------------------------
    def inject_hazard(self, x: float | None = None, y: float | None = None, radius: float = 25.0) -> dict:
        x = float(self.target[0] if x is None else x)
        y = float(self.target[1] if y is None else y)
        self.terrain.add_hazard_field(x, y, radius, self.seeds.stream("hazard_injection"))
        d_target = float(np.hypot(x - self.target[0], y - self.target[1]))
        affects = d_target < radius + self.cfg.site.footprint_radius + 4.0
        self.obstacles.append({"x": x, "y": y, "radius": radius, "t": round(self.t, 2), "affects_target": affects})
        self._event("injection", f"Obstacle field placed in TRUE terrain at ({x:.0f}, {y:.0f}) r={radius:.0f} m, "
                                 f"{d_target:.0f} m from the current target"
                                 + (" — the lander must detect it by lidar and re-plan" if affects else
                                    " — outside the landing footprint"))
        return {"x": x, "y": y, "radius": radius, "distance_to_target_m": d_target, "affects_target": affects,
                "can_still_divert": self._agl_true() > self.cfg.supervisor.min_divert_agl and not self.supervisor.terminal}

    def set_environment(self, wind_speed: float | None = None, wind_dir_deg: float | None = None,
                        gust_std: float | None = None, dust: float | None = None) -> dict:
        """Live environmental conditions. Wind/gusts change the true atmosphere the lander flies through
        (the guidance closes the loop on the resulting drift); dust degrades the hazard lidar."""
        env = self.environment
        airless = self.cfg.planet.rho0 <= 0.0
        if not airless:
            if wind_speed is not None: env["wind_speed"] = float(wind_speed)
            if wind_dir_deg is not None: env["wind_dir_deg"] = float(wind_dir_deg)
            if gust_std is not None: env["gust_std"] = float(gust_std)
            if dust is not None: env["dust"] = float(np.clip(dust, 0.0, 1.0))
            a = np.radians(env["wind_dir_deg"])
            self.cfg.planet.wind = [env["wind_speed"] * np.cos(a), env["wind_speed"] * np.sin(a), 0.0]
            self.cfg.planet.gust_std = env["gust_std"]
            dp, nb, npm, mr = self._lidar_base
            d = env["dust"]
            L = self.cfg.lidar
            L.detect_prob, L.range_noise_base, L.range_noise_per_m, L.max_range = dp * (1 - 0.45 * d), nb * (1 + 3 * d), npm * (1 + 3 * d), mr * (1 - 0.5 * d)
        self._event("environment", ("Environment unchanged: airless body (no wind, no dust storms)" if airless else
                                    f"Environment: wind {env['wind_speed']:.1f} m/s from {env['wind_dir_deg']:.0f}°, "
                                    f"gusts σ {env['gust_std']:.1f} m/s, dust opacity {env['dust']:.2f}"))
        return {**env, "airless": airless}

    def inject_disturbance(self, force: list[float], duration: float = 3.0, wind: list[float] | None = None) -> dict:
        self.lander.ext_force = np.asarray(force, float)
        self._disturb_until = self.t + duration
        if wind is not None:
            self.atm.extra_wind = np.asarray(wind, float)
        self._event("injection", f"Disturbance force {force} N for {duration}s" + (f", wind {wind}" if wind else ""))
        return {"force": force, "duration": duration, "wind": wind}

    def run(self, max_time: float | None = None) -> dict:
        t_wall = time.perf_counter()
        limit = max_time or self.cfg.supervisor.max_mission_time + 1
        while not self.supervisor.terminal and self.t < limit:
            self.step()
        self.wall_time += time.perf_counter() - t_wall
        return self.result or {}

    def debrief(self) -> dict:
        tl = self.telemetry
        return {"result": self.result, "config": self.cfg.to_dict(), "decisions": self.audit.to_list(),
                "events": self.events, "phase_history": self.supervisor.history,
                "series": {
                    "t": [f["t"] for f in tl],
                    "agl": [f["truth"]["agl"] for f in tl],
                    "vz": [f["truth"]["velocity"][2] for f in tl],
                    "fuel": [f["truth"]["fuel"] for f in tl],
                    "throttle": [f["actuators"]["throttle"] for f in tl],
                    "pos_err": [float(np.linalg.norm(f["error"]["position"])) for f in tl],
                    "pos_sigma": [float(np.linalg.norm(f["estimate"]["sigma"][0:3])) for f in tl],
                }}
