"""Perceived terrain for the lander: orbital a-priori DEM + close-range lidar hazard mapping.

Nothing in this module is read by the autonomy stack *except* the perceived
products it builds. The true terrain is accessed only inside the sensing
functions to synthesise measurements, with sensor-limited resolution,
noise, detection probability and navigation-induced registration error.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from simulation.touchdown.terrain import Terrain, heights_at


class OrbitalDEM:
    """Low-resolution prior map (HiRISE-like DEM): block-averaged truth + noise, no rocks."""

    def __init__(self, terrain: Terrain, rng: np.random.Generator, block: int = 5, noise_m: float = 0.5):
        h = terrain.heights
        n = (h.shape[0] // block) * block
        coarse = h[:n, :n].reshape(n // block, block, n // block, block).mean(axis=(1, 3))
        coarse += rng.normal(0, noise_m, coarse.shape)
        self.res = terrain.res * block
        self.origin = terrain.origin + terrain.res * (block - 1) / 2
        self.h = coarse
        self.n = coarse.shape[0]

    def height(self, x: float, y: float) -> float:
        fx = min(max((x - self.origin) / self.res, 0.0), self.n - 1.001)
        fy = min(max((y - self.origin) / self.res, 0.0), self.n - 1.001)
        i, j = int(fx), int(fy)
        dx, dy = fx - i, fy - j
        h = self.h
        return float((1 - dx) * (1 - dy) * h[i, j] + dx * (1 - dy) * h[i + 1, j]
                     + (1 - dx) * dy * h[i, j + 1] + dx * dy * h[i + 1, j + 1])

    def gradient(self, x: float, y: float):
        e = self.res * 0.5
        return ((self.height(x + e, y) - self.height(x - e, y)) / (2 * e),
                (self.height(x, y + e) - self.height(x, y - e)) / (2 * e))


@dataclass
class LidarConfig:
    max_range: float = 900.0
    fov_radius_frac: float = 0.45      # scanned ground radius = frac * AGL (+ min)
    min_radius: float = 40.0
    max_radius: float = 220.0
    cell: float = 2.0
    range_noise_base: float = 0.08
    range_noise_per_m: float = 0.0006
    rock_thresh_base: float = 0.15     # smallest detectable rock height at 0 range [m]
    rock_thresh_per_m: float = 0.0009
    detect_prob: float = 0.95
    # hazard sensor type: "lidar" (active, works in shadow) or "camera" (passive, e.g. Vikram LHDAC: needs sunlight,
    # heights only inferred, smallest visible rock set by pixel size). Camera values are assumptions, not published.
    sensor: str = "lidar"
    camera_fov_deg: float = 30.0
    camera_pixels: int = 1024
    camera_max_range: float = 2000.0
    camera_height_noise_base: float = 0.25
    camera_height_noise_per_m: float = 0.002
    sun_elevation_deg: float = 30.0
    # camera only: combine scans, remember rocks, and label each site SAFE, UNSAFE or UNCERTAIN
    camera_evidence: bool = False
    fused_floor_m: float = 0.06        # combined height noise never goes below this, because scan errors can repeat (assumption)
    sun_azimuth_deg: float = 90.0      # direction the light comes FROM, degrees from +x toward +y


class PerceivedHazardMap:
    """Accumulated perceived terrain in the lander's *estimated* navigation frame."""

    def __init__(self, cfg: LidarConfig):
        self.cfg = cfg
        self.cells: dict[tuple[int, int], tuple[float, float]] = {}   # (i, j) -> (height, quality_range)
        self.rocks: list[tuple[float, float, float, float]] = []      # x, y, radius, height (perceived)
        self.scans = 0
        self.scan_regions: list[tuple[float, float, float]] = []
        self.fused: dict[tuple[int, int], list[float]] = {}           # (i, j) -> [height, sigma, scans]
        self.tracks: list[dict] = []                                  # rocks remembered across scans
        self.detail: list[tuple[float, float, float, float]] = []     # x, y, radius, smallest visible rock radius

    @property
    def evidence(self) -> bool:
        return self.cfg.camera_evidence and self.cfg.sensor == "camera"

    def scan(self, terrain: Terrain, true_pos: np.ndarray, est_pos: np.ndarray, agl: float,
             center_est: np.ndarray, rng: np.random.Generator) -> dict:
        c = self.cfg
        camera = c.sensor == "camera"
        if agl > (c.camera_max_range if camera else c.max_range):
            return {"performed": False, "reason": "out of range"}
        if camera:
            radius = float(np.clip(agl * np.tan(np.radians(c.camera_fov_deg) / 2), c.min_radius, c.max_radius))
            gsd = 2.0 * radius / c.camera_pixels                      # ground size of one pixel [m]
            sigma_h = c.camera_height_noise_base + c.camera_height_noise_per_m * agl
        else:
            radius = float(np.clip(c.fov_radius_frac * agl, c.min_radius, c.max_radius))
            sigma_h = c.range_noise_base + c.range_noise_per_m * agl
        reg_err = np.asarray(est_pos[:2]) - np.asarray(true_pos[:2])   # map registration error from nav error
        ci = np.arange(-radius, radius + 1e-9, c.cell)
        GX, GY = np.meshgrid(center_est[0] + ci, center_est[1] + ci, indexing="ij")
        mask = (GX - center_est[0]) ** 2 + (GY - center_est[1]) ** 2 <= radius ** 2
        gx, gy = GX[mask], GY[mask]
        n_total = int(mask.sum())
        if camera:                                                    # passive: shadowed ground is not seen
            lit = self._lit(terrain, gx - reg_err[0], gy - reg_err[1])
            gx, gy = gx[lit], gy[lit]
        h_true = heights_at(terrain, gx - reg_err[0], gy - reg_err[1])
        h_meas = h_true + rng.normal(0, sigma_h, h_true.shape)
        for x, y, h in zip(gx, gy, h_meas):
            key = (int(round(x / c.cell)), int(round(y / c.cell)))
            old = self.cells.get(key)
            if old is None or agl <= old[1]:
                self.cells[key] = (float(h), float(agl))
            if self.evidence:
                self._fuse(key, float(h), float(sigma_h))
        # rocks
        thresh = c.rock_thresh_base + c.rock_thresh_per_m * agl
        cand = terrain.rocks_near(center_est[0] - reg_err[0], center_est[1] - reg_err[1], radius)
        new_rocks = []
        pos_noise = 0.3 + 0.002 * agl
        for x, y, r, hgt in cand:
            if camera:                                  # visible if >= 3 pixels across and in sunlight
                if 2.0 * r < 3.0 * gsd or not self._lit(terrain, np.array([x]), np.array([y]))[0]                         or rng.random() > c.detect_prob:
                    continue
            elif hgt < thresh or rng.random() > c.detect_prob:
                continue
            px, py = x + reg_err[0] + rng.normal(0, pos_noise), y + reg_err[1] + rng.normal(0, pos_noise)
            new_rocks.append((float(px), float(py), float(r), float(hgt + rng.normal(0, sigma_h))))
        # replace previously perceived rocks inside this region (newer scan supersedes)
        if self.evidence:
            self._track(new_rocks, center_est, radius, sigma_h, pos_noise, 1.5 * gsd)
            self.detail = [*self.detail[-19:], (float(center_est[0]), float(center_est[1]), radius, 1.5 * gsd)]
        self.rocks = [rk for rk in self.rocks if (rk[0] - center_est[0]) ** 2 + (rk[1] - center_est[1]) ** 2 > radius ** 2]
        self.rocks.extend(new_rocks)
        self.scans += 1
        self.scan_regions.append((float(center_est[0]), float(center_est[1]), radius))
        out = {"performed": True, "radius": radius, "rock_threshold_m": thresh, "cells": int(len(gx)),
               "rocks_detected": len(new_rocks), "height_noise_m": sigma_h, "sensor": c.sensor}
        if camera:
            out.update({"rock_threshold_m": 1.5 * gsd, "pixel_size_m": gsd, "shadowed_fraction": 1.0 - len(gx) / max(n_total, 1)})
        return out

    def _lit(self, terrain: Terrain, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Self-shadowing test: ground facing away from the sun more steeply than the sun's elevation is dark."""
        c = self.cfg
        az = np.radians(c.sun_azimuth_deg)
        d = np.array([np.cos(az), np.sin(az)]) * c.cell          # step toward the sun
        rise = heights_at(terrain, x + d[0], y + d[1]) - heights_at(terrain, x - d[0], y - d[1])
        return rise / (2 * c.cell) < np.tan(np.radians(c.sun_elevation_deg))

    def _fuse(self, key: tuple[int, int], h: float, sigma: float) -> None:
        """Combine one new height with the earlier ones. If they clearly disagree, the ground has changed: start again."""
        old = self.fused.get(key)
        if old is None or abs(h - old[0]) > 4.0 * np.hypot(sigma, old[1]):
            self.fused[key] = [h, sigma, 1]
            return
        w0, w1 = 1.0 / old[1] ** 2, 1.0 / sigma ** 2
        self.fused[key] = [(w0 * old[0] + w1 * h) / (w0 + w1), max((w0 + w1) ** -0.5, self.cfg.fused_floor_m), old[2] + 1]

    def _track(self, seen: list, center, radius: float, sigma_h: float, pos_noise: float, smallest: float) -> None:
        """Match rocks between scans. One scan can miss a real rock, so it's only removed after 4 misses in a row."""
        free = list(range(len(self.tracks)))
        matched = set()
        new = []
        for x, y, r, h in seen:
            best, best_d = None, None
            for k in free:
                t = self.tracks[k]
                d = float(np.hypot(t["x"] - x, t["y"] - y))
                if d < 3.0 * np.hypot(pos_noise, t["noise"]) and abs(t["r"] - r) < 0.3 * max(t["r"], r) and (best is None or d < best_d):
                    best, best_d = k, d
            if best is None:
                new.append({"x": x, "y": y, "r": r, "h": h, "var": sigma_h ** 2, "noise": pos_noise, "hits": 1, "misses": 0})
                continue
            free.remove(best)
            matched.add(best)
            t = self.tracks[best]
            w0, w1 = 1.0 / t["noise"] ** 2, 1.0 / pos_noise ** 2
            t["x"], t["y"] = (w0 * t["x"] + w1 * x) / (w0 + w1), (w0 * t["y"] + w1 * y) / (w0 + w1)
            t["noise"] = max((w0 + w1) ** -0.5, 0.2)
            v0, v1 = 1.0 / t["var"], 1.0 / sigma_h ** 2
            t["h"] = (v0 * t["h"] + v1 * h) / (v0 + v1)
            t["var"] = max(1.0 / (v0 + v1), self.cfg.fused_floor_m ** 2)
            t["r"] = max(t["r"], r)
            t["hits"], t["misses"] = t["hits"] + 1, 0
        keep = []
        for k, t in enumerate(self.tracks):
            inside = np.hypot(t["x"] - center[0], t["y"] - center[1]) < radius - 2.0
            if k not in matched and inside and t["r"] >= 1.1 * smallest:      # it should have been seen
                t["misses"] += 1
            if t["misses"] < 4:
                keep.append(t)
        self.tracks = keep + new

    def smallest_visible(self, x: float, y: float, r: float) -> float:
        """Radius of the smallest rock that at least one scan of this whole area could have seen [m]."""
        return min((s for cx, cy, radius, s in self.detail if np.hypot(cx - x, cy - y) + r <= radius), default=float("inf"))

    def fused_patch(self, x: float, y: float, r: float) -> tuple[np.ndarray, int]:
        """Combined heights in a circle (x, y, height, sigma), and how many cells haven't been seen (e.g. in shadow)."""
        c = self.cfg.cell
        k = int(np.ceil(r / c)) + 1
        ix, iy = int(round(x / c)), int(round(y / c))
        pts, missing = [], 0
        for i in range(ix - k, ix + k + 1):
            for j in range(iy - k, iy + k + 1):
                if (i * c - x) ** 2 + (j * c - y) ** 2 <= r * r:
                    v = self.fused.get((i, j))
                    if v is None:
                        missing += 1
                    else:
                        pts.append((i * c, j * c, v[0], v[1]))
        return (np.array(pts) if pts else np.zeros((0, 4))), missing

    def covered(self, x: float, y: float, r: float) -> bool:
        c = self.cfg.cell
        for dx in (-r, 0, r):
            for dy in (-r, 0, r):
                if (int(round((x + dx) / c)), int(round((y + dy) / c))) not in self.cells:
                    return False
        return True

    def patch(self, x: float, y: float, r: float) -> np.ndarray:
        c = self.cfg.cell
        pts = []
        k = int(np.ceil(r / c))
        ix, iy = int(round(x / c)), int(round(y / c))
        for i in range(ix - k, ix + k + 1):
            for j in range(iy - k, iy + k + 1):
                v = self.cells.get((i, j))
                if v is not None and (i * c - x) ** 2 + (j * c - y) ** 2 <= r * r:
                    sig = self.cfg.range_noise_base + self.cfg.range_noise_per_m * v[1]
                    pts.append((i * c, j * c, v[0], sig))
        return np.array(pts) if pts else np.zeros((0, 4))

    def to_dict(self, max_cells: int = 4000) -> dict:
        items = list(self.cells.items())
        step = max(1, len(items) // max_cells)
        return {"cell": self.cfg.cell, "scans": self.scans, "regions": self.scan_regions[-5:],
                "rocks": [list(r) for r in self.rocks],
                "cells": [[k[0] * self.cfg.cell, k[1] * self.cfg.cell, round(v[0], 2)] for k, v in items[::step]]}
