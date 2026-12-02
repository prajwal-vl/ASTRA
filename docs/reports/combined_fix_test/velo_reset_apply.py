import ast
import pathlib
import sys

root, out = pathlib.Path(sys.argv[1]), {}


def edit(name, pairs):
    p = root / name
    b = p.read_bytes()
    bom, n = b.startswith(b"\xef\xbb\xbf"), "\r\n" if b"\r\n" in b else "\n"
    t = b.decode("utf-8-sig").replace("\r\n", "\n")
    for a, c in pairs:
        assert t.count(a) == 1, (name, t.count(a), a[:80])
        t = t.replace(a, c)
    ast.parse(t)
    out[p] = (b"\xef\xbb\xbf" if bom else b"") + t.replace("\n", n).encode("utf-8")


edit("autonomy/estimation/lander_ekf.py", [
    ("    def _condition(self) -> None:\n", '''    def widen_after_velocity_fault(self) -> None:
        """Trust the estimate less after the velocimeter is isolated.

        Before it was found, its drift may have pulled the estimate off while the filter stayed too sure of itself.
        The filter would then reject every correct height reading and never recover. These values cover a 1.5 m/s
        speed error (0.05 m/s^2 for about 30 s) and the height error that builds up during that time.
        """
        extra = np.zeros(12)
        extra[0:2], extra[2], extra[3:6] = 5.0, 20.0, 2.0          # m, m and m/s
        self.P = self.P + np.diag(extra ** 2)
        self._condition()

    def _condition(self) -> None:
'''),
])
edit("simulation/touchdown/mission.py", [
    ("    preset: str | None = None               # id of the vehicle preset",
     "    velocimeter_reset: bool = False         # trust the estimate less after the velocimeter is isolated, so it can recover\n"
     "    preset: str | None = None               # id of the vehicle preset"),
    ("        if self.cfg.health_aware_guidance and not self._nav_rules:",
     '''        if c["channel"] == "velocimeter" and self.cfg.velocimeter_reset:
            self.ekf.widen_after_velocity_fault()
            self._event("sensor_health", "Navigation trusts its estimate less, so the working sensors can correct it")
        if self.cfg.health_aware_guidance and not self._nav_rules:'''),
])
edit("simulation/presets.py", [
    ('    if c.lidar.sensor not in ("lidar", "camera"):\n',
     '    if not isinstance(c.velocimeter_reset, bool):\n        raise ValueError("velocimeter_reset must be true or false")\n'
     '    if c.lidar.sensor not in ("lidar", "camera"):\n'),
] + ([('            "health_aware_guidance": True,\n            "lidar": {"sensor": "camera"',
       '            "health_aware_guidance": True,\n            "velocimeter_reset": True,\n            "lidar": {"sensor": "camera"')]
     if "--enable" in sys.argv else []))
for p, b in out.items():
    p.write_bytes(b)
    print("updated", p.relative_to(root))
