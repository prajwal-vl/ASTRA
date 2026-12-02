"""Programmatic URDF for the ASTRA six-wheel rocker-bogie rover.

Kinematic tree:
  chassis
   ├─ rocker_L (revolute, y-axis, passive)  ── wheel_FL (continuous)
   │     └─ bogie_L (revolute, y-axis, passive) ── wheel_ML, wheel_RL
   └─ rocker_R  (mirror)                    ── wheel_FR ; bogie_R ── wheel_MR, wheel_RR
The left/right rockers are coupled by a differential (PyBullet JOINT_GEAR
constraint) so the chassis pitch is the average of the two rocker angles.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RoverGeometry:
    chassis_mass: float = 45.0
    chassis_size: tuple = (0.9, 0.6, 0.2)
    rocker_mass: float = 2.0
    bogie_mass: float = 1.5
    wheel_mass: float = 2.0
    wheel_radius: float = 0.16
    wheel_width: float = 0.10
    rocker_y: float = 0.38
    wheel_y_offset: float = 0.09
    length_scale: float = 1.0        # arms, front to back (1 = the default rover)
    height_scale: float = 1.0        # arms, top to bottom
    climb_height: float = 0.25       # tallest rock it can drive over [m]
    steered: bool = False            # steering motors on the front and rear wheels
    damping_scale: float = 1.0       # passive joints: heavier rovers need more

    @staticmethod
    def from_vehicle(size: dict, mass: float) -> "RoverGeometry":
        """A rover with real sizes [m]. Body, arm and wheel masses keep the default rover's shares of the total."""
        g = RoverGeometry()
        k = mass / g.total_mass
        length, width = float(size["length"]), float(size["width"])
        g.wheel_radius, g.wheel_width = float(size["wheel_radius"]), float(size["wheel_width"])
        g.length_scale = (length - 2 * g.wheel_radius) / 1.12              # 1.12 m: the default wheelbase
        g.height_scale = float(size["wheel_to_body"]) / 0.30               # wheel centre up to body centre
        g.rocker_y = (width - g.wheel_width) / 2 - g.wheel_y_offset        # so the outside of the wheels matches the width
        g.chassis_size = tuple(float(v) for v in size["chassis"])
        g.climb_height = float(size["climb_height"])
        g.chassis_mass, g.rocker_mass, g.bogie_mass, g.wheel_mass = (
            k * g.chassis_mass, k * g.rocker_mass, k * g.bogie_mass, k * g.wheel_mass)
        g.damping_scale = k * g.length_scale
        if size.get("steered"):
            g.steered = True
            g.chassis_mass -= 4 * g.steer_mass
        return g

    @property
    def half_width(self) -> float:
        return self.track_width / 2 + self.wheel_width / 2

    @property
    def corner_reach(self) -> float:
        """Distance from the centre to the outside corner of a wheel. The rover needs this much space when it turns."""
        return float((((1.12 * self.length_scale) / 2 + self.wheel_radius) ** 2 + self.half_width ** 2) ** 0.5)

    @property
    def start_height(self) -> float:
        """Start with the wheels just above the ground (0.62 m for the default rover)."""
        return 0.62 + 0.30 * (self.height_scale - 1.0) + (self.wheel_radius - 0.16)

    @property
    def total_mass(self) -> float:
        return (self.chassis_mass + 2 * self.rocker_mass + 2 * self.bogie_mass + 6 * self.wheel_mass
                + (4 * self.steer_mass if self.steered else 0.0))

    @property
    def steer_mass(self) -> float:
        """One steering motor [kg]. It's taken from the body's mass (assumption)."""
        return 0.15 * self.wheel_mass

    def wheel_xy(self) -> list[tuple[float, float]]:
        """Where each wheel is, forward and left of the centre, in WHEEL_ORDER [m]."""
        x = {"F": 0.55 * self.length_scale, "M": -0.03 * self.length_scale, "R": -0.57 * self.length_scale}
        return [(x[w[0]], self.track_width / 2 * (1 if w[1] == "L" else -1)) for w in WHEEL_ORDER]

    @property
    def track_width(self) -> float:
        return 2 * (self.rocker_y + self.wheel_y_offset)


WHEEL_ORDER = ["FL", "ML", "RL", "FR", "MR", "RR"]


def _box_inertia(m, x, y, z):
    return m * (y * y + z * z) / 12, m * (x * x + z * z) / 12, m * (x * x + y * y) / 12


def _link(name, mass, inertia, visual, collision=None, color="0.8 0.78 0.7 1"):
    ixx, iyy, izz = inertia
    col = collision if collision is not None else visual
    return f"""
  <link name="{name}">
    <inertial><origin xyz="0 0 0"/><mass value="{mass}"/>
      <inertia ixx="{ixx:.5f}" ixy="0" ixz="0" iyy="{iyy:.5f}" iyz="0" izz="{izz:.5f}"/></inertial>
    <visual>{visual}<material name="{name}_m"><color rgba="{color}"/></material></visual>
    {f'<collision>{col}</collision>' if col else ''}
  </link>"""


def build_urdf(g: RoverGeometry) -> str:
    cx, cy, cz = g.chassis_size
    r, w = g.wheel_radius, g.wheel_width
    wheel_geom = f'<origin rpy="1.5708 0 0"/><geometry><cylinder radius="{r}" length="{w}"/></geometry>'
    wi = (g.wheel_mass * (3 * r * r + w * w) / 12, g.wheel_mass * r * r / 2, g.wheel_mass * (3 * r * r + w * w) / 12)
    ls, hs, ds = g.length_scale, g.height_scale, g.damping_scale
    parts = ['<?xml version="1.0"?>\n<robot name="astra_rover">']
    parts.append(_link("chassis", g.chassis_mass, _box_inertia(g.chassis_mass, cx, cy, cz),
                       f'<geometry><box size="{cx} {cy} {cz}"/></geometry>', color="0.93 0.91 0.84 1"))
    joints = []
    for side, s in (("L", 1), ("R", -1)):
        rocker_geom = f'<origin xyz="0.0 0 {-0.12 * hs}" rpy="0 0.35 0"/><geometry><box size="{0.95 * ls} 0.04 0.05"/></geometry>'
        parts.append(_link(f"rocker_{side}", g.rocker_mass, _box_inertia(g.rocker_mass, 0.95 * ls, 0.04, 0.05),
                           rocker_geom, collision="", color="0.47 0.58 0.47 1"))
        joints.append(f"""
  <joint name="rocker_{side}_joint" type="revolute"><parent link="chassis"/><child link="rocker_{side}"/>
    <origin xyz="{0.1 * ls} {s * g.rocker_y} {-0.05 * hs}"/><axis xyz="0 1 0"/><limit lower="-0.4" upper="0.4" effort="0" velocity="10"/>
    <dynamics damping="{2.0 * ds}"/></joint>""")
        bogie_geom = f'<origin xyz="0 0 {-0.05 * hs}"/><geometry><box size="{0.6 * ls} 0.04 0.05"/></geometry>'
        parts.append(_link(f"bogie_{side}", g.bogie_mass, _box_inertia(g.bogie_mass, 0.6 * ls, 0.04, 0.05),
                           bogie_geom, collision="", color="0.47 0.58 0.47 1"))
        joints.append(f"""
  <joint name="bogie_{side}_joint" type="revolute"><parent link="rocker_{side}"/><child link="bogie_{side}"/>
    <origin xyz="{-0.4 * ls} 0 {-0.15 * hs}"/><axis xyz="0 1 0"/><limit lower="-0.5" upper="0.5" effort="0" velocity="10"/>
    <dynamics damping="{1.0 * ds}"/></joint>""")
        for pos, parent, xyz in (("F", f"rocker_{side}", f"{0.45 * ls} {s * g.wheel_y_offset} {-0.25 * hs}"),
                                 ("M", f"bogie_{side}", f"{0.27 * ls} {s * g.wheel_y_offset} {-0.10 * hs}"),
                                 ("R", f"bogie_{side}", f"{-0.27 * ls} {s * g.wheel_y_offset} {-0.10 * hs}")):
            name = f"wheel_{pos}{side}"
            if g.steered and pos in "FR":             # the wheel hangs from a steering joint that turns about z
                e = 0.5 * r
                parts.append(_link(f"steer_{pos}{side}", g.steer_mass, _box_inertia(g.steer_mass, e, e, e),
                                   f'<geometry><box size="{e / 2} {e / 2} {e / 2}"/></geometry>', collision=""))
                joints.append(f"""
  <joint name="steer_{pos}{side}_joint" type="revolute"><parent link="{parent}"/><child link="steer_{pos}{side}"/>
    <origin xyz="{xyz}"/><axis xyz="0 0 1"/><limit lower="-1.6" upper="1.6" effort="10000" velocity="2"/></joint>""")
                parent, xyz = f"steer_{pos}{side}", "0 0 0"
            parts.append(_link(name, g.wheel_mass, wi, wheel_geom, color="0.2 0.22 0.2 1"))
            joints.append(f"""
  <joint name="{name}_joint" type="continuous"><parent link="{parent}"/><child link="{name}"/>
    <origin xyz="{xyz}"/><axis xyz="0 1 0"/><dynamics damping="0.0"/></joint>""")
    parts.extend(joints)
    parts.append("\n</robot>\n")
    return "".join(parts)
