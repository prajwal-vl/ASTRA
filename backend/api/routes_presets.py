"""Vehicle presets (real landers/rovers + user-imported JSON) and applying them to a module session."""
from __future__ import annotations

import copy
import threading
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.api.ppo_limits import check_network
from backend.core.config import settings
from backend.orchestration.session import manager
from simulation import presets as P

router = APIRouter(prefix="/api/presets", tags=["presets"])
_apply_lock = threading.Lock()          # two preset changes must not tear down or replace sessions at the same time


class PresetIn(BaseModel):
    id: str
    module: str
    name: str
    config: dict[str, Any]
    body: str | None = None
    description: str | None = None
    specs: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    real_max_speed: float | None = None


class ApplyRequest(BaseModel):
    overrides: dict[str, Any] = Field(default_factory=dict, description="nested config overrides applied on top of the preset")


def _summary(p: dict) -> dict:
    out = {k: p.get(k) for k in ("id", "module", "body", "name", "description")}
    out["custom"], out["mission"] = bool(p.get("custom")), bool(p.get("mission"))
    out["assumptions"] = list(p.get("assumptions") or [])
    out["terrain_warnings"] = dict(p.get("terrain_warnings") or {})
    # without real sizes, a rover uses the standard rover's size, wheels and 3D model
    out["simplified"] = p["module"] == "rover" and not p["config"].get("vehicle")
    if p["module"] == "touchdown":
        out["thrust_to_weight"] = round(P.thrust_to_weight(p["config"]), 3)
    else:
        out["time_scale"] = p.get("time_scale")
    return out


@router.get("")
def list_presets(module: str | None = None):
    return [_summary(p) for p in P.list_presets(settings.data_dir) if module in (None, p["module"])]


@router.get("/{pid}")
def get_preset(pid: str):
    p = P.get_preset(pid, settings.data_dir)
    if p is None:
        raise HTTPException(404, f"unknown preset {pid}")
    return p


@router.post("/import")
def import_preset(p: PresetIn):
    try:
        return P.save_custom(p.model_dump(exclude_none=True), settings.data_dir)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.delete("/{pid}")
def delete_preset(pid: str):
    if not P.delete_custom(pid, settings.data_dir):
        raise HTTPException(404, "no such custom preset (built-in presets cannot be deleted)")
    return {"deleted": pid}


@router.get("/export/{module}")
def export_active(module: str):
    """Current session config of a module as an importable preset skeleton."""
    s = manager.get(module)
    if s is None:
        raise HTTPException(404, f"no configured {module} session")
    return {"id": "my_vehicle", "module": module, "name": "Exported configuration", "config": s.config}


@router.post("/{pid}/apply")
def apply_preset(pid: str, req: ApplyRequest = ApplyRequest()):
    """Configure the module's simulation session from a preset (+ overrides). Does not start it."""
    with _apply_lock:
        return _apply(pid, req)


def _apply(pid: str, req: ApplyRequest) -> dict:
    try:
        module, d = P.build_config_dict(pid, req.overrides, settings.data_dir)
    except KeyError as e:
        raise HTTPException(404, f"unknown preset {pid}") from e
    # check everything before the old session is touched
    try:
        P.check_config(module, d)
        P.check_world(P.get_preset(pid, settings.data_dir), d)
    except ImportError as e:
        raise HTTPException(503, "this module is unavailable (a required package could not be loaded)") from e
    except (TypeError, ValueError) as e:
        raise HTTPException(422, str(e)) from e
    if module == "touchdown":
        from simulation.touchdown.mission import TouchdownConfig, TouchdownMission
        try:
            check_network(TouchdownConfig.from_dict(copy.deepcopy(d)))
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        try:
            TouchdownMission(TouchdownConfig.from_dict(d))      # validate eagerly
        except Exception as e:  # noqa: BLE001
            raise HTTPException(422, f"preset produced an invalid mission: {e}") from e
        # a fresh copy for every mission, so one run can't change the next run's settings
        s = manager.configure("touchdown", lambda: TouchdownMission(TouchdownConfig.from_dict(copy.deepcopy(d))), d)
        s.preset_id = pid
        return {**s.info(), "preset": pid, "resolved": s.starting_config}
    try:
        from backend.api.routes_rover import RoverConfig, RoverMission
    except ImportError as e:
        raise HTTPException(503, "rover module unavailable (pybullet not installed)") from e
    from shared.enums import SimStatus
    old = manager.get("rover")
    if old is not None:                    # same tear-down as routes_rover: one PyBullet world at a time
        old._stop.set()
        if old._thread and old._thread.is_alive():
            old._thread.join(timeout=5)
        with old.lock:
            old.mission.close()
        old.status = SimStatus.IDLE
    s = manager.configure("rover", lambda: RoverMission(RoverConfig.from_dict(copy.deepcopy(d))), d)
    s.preset_id = pid
    return {**s.info(), "preset": pid, "resolved": s.starting_config}
