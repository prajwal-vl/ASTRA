"""Measure a vehicle's shape from a CAD file.

Only geometry is measured. Thrust, Isp, fuel, throttle and limits aren't in a shape, so they're never filled in.
Inertia and centre of mass assume that the mass is spread evenly through a closed shape. Real vehicles aren't like that
(tanks, engines), so the result says so.

The file is read in a separate process with time and memory limits: python -m simulation.cad FILE OPTIONS_JSON
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 60_000_000
MAX_TRIANGLES = 2_000_000
PREVIEW_TRIANGLES = 30_000
TIME_LIMIT_S = 120
MEMORY_LIMIT = 4 * 1024 ** 3
CAD = {".step", ".stp", ".iges", ".igs"}             # these files store their own units
MESH = {".stl", ".obj", ".ply"}                      # these don't, so the user must choose
UNITS = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254, "ft": 0.3048}
# turns the chosen up axis into z
TURN = {"z": np.eye(3), "y": np.array([[1.0, 0, 0], [0, 0, -1], [0, 1, 0]]), "x": np.array([[0, 0, -1.0], [0, 1, 0], [1, 0, 0]])}


class CadError(ValueError):
    """A problem to show to the user."""


def check_request(name: str, size: int, units: str | None, up: str, mass: float | None) -> str:
    ext = Path(name).suffix.lower()
    if ext not in CAD | MESH | {".glb"}:
        raise CadError("Choose a STEP, IGES, STL, OBJ, PLY or GLB file.")
    if not 0 < size <= MAX_BYTES:
        raise CadError(f"The file must be between 1 byte and {MAX_BYTES // 1_000_000} MB.")
    if ext in MESH and units not in UNITS:
        raise CadError(f"{ext[1:].upper()} files don't store units. Choose one of: {', '.join(UNITS)}.")
    if up not in TURN:
        raise CadError("The up direction must be x, y or z.")
    if mass is not None and not (np.isfinite(mass) and 0 < mass <= 1e6):
        raise CadError("Mass must be above 0 and at most 1,000,000 kg.")
    return ext


def inspect(name: str, data: bytes, units: str | None = None, up: str = "z", mass: float | None = None) -> dict:
    """Read a file safely in another process. Raises CadError if it can't be used."""
    ext = check_request(name, len(data), units, up, mass)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"model{ext}"            # the uploaded name is never used as a path
        path.write_bytes(data)
        options = json.dumps({"units": units, "up": up, "mass": mass})
        env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
        try:
            p = subprocess.run([sys.executable, "-m", "simulation.cad", str(path), options], cwd=ROOT, env=env,
                               capture_output=True, timeout=TIME_LIMIT_S)
        except subprocess.TimeoutExpired as e:
            raise CadError(f"Reading this file took more than {TIME_LIMIT_S} s. Simplify the model and try again.") from e
    lines = p.stdout.decode("utf-8", "replace").strip().splitlines()
    try:
        out = json.loads(lines[-1])
    except (IndexError, ValueError) as e:
        raise CadError("This file couldn't be read. It may be damaged or too complex.") from e
    if "error" in out:
        raise CadError(out["error"])
    return {"file": Path(name.replace("\\", "/")).name, **out}


# ---------------------------------------------------------------------- inside the reader process
def _load(path: Path):
    import trimesh

    ext = path.suffix
    if ext in CAD:
        import cascadio
        data = cascadio.to_glb_bytes(path.read_bytes(), cascadio.FileType.STEP if ext in (".step", ".stp") else cascadio.FileType.IGES,
                                     tol_linear=0.01, tol_angular=0.3)
        if not data:
            raise CadError("This CAD file has no usable shape.")
        with tempfile.NamedTemporaryFile(suffix=".glb") as f:
            f.write(data)
            f.flush()
            scene = trimesh.load(f.name, file_type="glb", process=False)
    else:
        with path.open("rb") as f:                     # opened as data, so the file can't load other files
            scene = trimesh.load(f, file_type=ext[1:], process=False)
    mesh = scene.to_mesh() if hasattr(scene, "to_mesh") else scene
    if not hasattr(mesh, "faces") or len(mesh.faces) == 0:
        raise CadError("This file has no usable 3D shape.")
    return mesh


def measure(mesh, scale: float, up: str, mass: float | None) -> dict:
    from scipy.spatial import ConvexHull, QhullError

    if len(mesh.faces) > MAX_TRIANGLES:
        raise CadError(f"This model has more than {MAX_TRIANGLES:,} triangles. Simplify it and try again.")
    if not np.isfinite(mesh.vertices).all():
        raise CadError("This model has invalid points.")
    mesh.apply_scale(scale)
    mesh.vertices = np.asarray(mesh.vertices) @ TURN[up].T
    mesh.merge_vertices(merge_tex=True, merge_norm=True)
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.remove_unreferenced_vertices()
    if len(mesh.faces) == 0:
        raise CadError("This file has no usable 3D shape.")
    V = np.asarray(mesh.vertices)
    low, size = V.min(0), np.ptp(V, axis=0)
    if size.min() <= 0:
        raise CadError("This shape is flat, so it isn't a vehicle.")
    solid = bool(mesh.is_watertight and mesh.is_winding_consistent)
    if solid and mesh.volume < 0:
        mesh.invert()
    solid = bool(solid and mesh.volume > 1e-9)
    centre = np.asarray(mesh.center_mass) if solid else None
    middle = centre[:2] if solid else low[:2] + size[:2] / 2
    feet = V[V[:, 2] <= low[2] + 0.02 * size[2]]        # the lowest 2 % of the shape
    try:
        area = float(ConvexHull(V[:, :2]).volume)       # in 2D, "volume" is the area
    except QhullError as e:
        raise CadError("This shape is flat, so it isn't a vehicle.") from e
    warnings = []
    if size.max() > 30 or size.max() < 0.1:
        warnings.append(f"The longest side is {size.max():.3g} m. Check the units.")
    if not solid:
        warnings.append("The shape isn't a closed solid, so its volume, centre of mass and inertia can't be measured.")
    out = {"size_m": size.tolist(), "triangles": int(len(mesh.faces)), "solid": solid,
           "parts": int(mesh.body_count) if len(mesh.faces) <= 200_000 else None,
           "volume_m3": float(mesh.volume) if solid else None,
           "centre_of_mass_m": [float(centre[0] - low[0] - size[0] / 2), float(centre[1] - low[1] - size[1] / 2),
                                float(centre[2] - low[2])] if solid else None,
           "footprint_radius_m": float(np.hypot(*(feet[:, :2] - middle).T).max()),
           "ref_area_m2": area, "leg_height_m": float(centre[2] - low[2]) if solid else None,
           "inertia_kg_m2": None, "density_kg_m3": None, "warnings": warnings}
    if solid and mass:
        I = np.asarray(mesh.moment_inertia) * (mass / mesh.volume)       # about the centre of mass
        diag = np.diag(I)
        out["inertia_kg_m2"], out["density_kg_m3"] = diag.tolist(), float(mass / mesh.volume)
        if np.abs(I - np.diag(diag)).max() > 0.1 * diag.min():
            warnings.append("The shape is lopsided. ASTRA uses only the main x, y and z inertia values.")
    out["notes"] = ["Centre of mass and inertia assume the mass is spread evenly. Use your design's values if you have them.",
                    "The footprint uses the lowest 2% of the shape. The drag area is the shape's outline seen from above, "
                    "with any gaps filled in.",
                    "Thrust, Isp, fuel, throttle and safety limits can't be measured from a shape, so you must enter them."]
    out["preview"] = preview(V, np.asarray(mesh.faces), low, size)
    return out


def preview(V: np.ndarray, F: np.ndarray, low: np.ndarray, size: np.ndarray) -> dict:
    """A smaller copy of the shape for the 3D view only: points on a grid, with the feet at height 0."""
    P = V - low - np.array([size[0] / 2, size[1] / 2, 0.0])
    cells = 400
    while len(F) > PREVIEW_TRIANGLES and cells > 8:
        key = np.round(P / size.max() * cells).astype(np.int64)
        _, first, group = np.unique(key, axis=0, return_index=True, return_inverse=True)
        faces = np.asarray(group).reshape(-1)[F]
        faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
        _, keep = np.unique(np.sort(faces, axis=1), axis=0, return_index=True)
        if len(keep) <= PREVIEW_TRIANGLES:
            P, F = P[first], faces[np.sort(keep)]
            break
        cells = int(cells * 0.7)
    return {"points": np.round(P, 4).ravel().tolist(), "faces": F[:PREVIEW_TRIANGLES].ravel().tolist()}


def main(path: str, options: str) -> dict:
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
        resource.setrlimit(resource.RLIMIT_CPU, (TIME_LIMIT_S, TIME_LIMIT_S))
    except (ImportError, ValueError, OSError):
        pass                                            # these limits aren't available on Windows
    o = json.loads(options)
    p = Path(path)
    try:
        # STEP, IGES and GLB readers already give metres
        scale = UNITS[o["units"]] if p.suffix in MESH else 1.0
        # GLB uses y as up. The CAD reader also writes GLB, but keeps the CAD file's own axes.
        return measure(_load(p), scale, o["up"], o["mass"])
    except CadError as e:
        return {"error": str(e)}
    except MemoryError:
        return {"error": "This model needs too much memory. Simplify it and try again."}
    except Exception as e:  # noqa: BLE001
        print(repr(e), file=sys.stderr)
        return {"error": "This file couldn't be read. It may be damaged, or use a feature that isn't supported."}


if __name__ == "__main__":
    print("\n" + json.dumps(main(sys.argv[1], sys.argv[2]), allow_nan=False))
