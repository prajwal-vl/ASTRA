"""Analysis endpoints that do not run a simulation: pre-flight feasibility and mission value."""
from __future__ import annotations

import copy
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from autonomy.planning.feasibility import preflight
from backend.core.config import settings
from simulation import presets as P
from simulation.touchdown.fault_schedule import ScheduledFault, schedule_conflict
from simulation.touchdown.mission import TouchdownConfig
from simulation.worlds import WORLDS

router = APIRouter(prefix="/api", tags=["analysis"])


class PreflightRequest(BaseModel):
    preset: str | None = Field(None, description="vehicle preset id; omit to check `config` alone")
    config: dict[str, Any] = Field(default_factory=dict, description="touchdown config (or overrides on the preset)")


def _config_from(req: PreflightRequest) -> TouchdownConfig:
    d = req.config
    if req.preset:
        try:
            module, d = P.build_config_dict(req.preset, req.config, settings.data_dir)
        except KeyError as e:
            raise HTTPException(404, f"unknown preset {req.preset}") from e
        if module != "touchdown":
            raise HTTPException(422, "pre-flight check applies to landers (touchdown presets)")
    try:
        P.check_config("touchdown", d)
        if req.preset:
            P.check_world(P.get_preset(req.preset, settings.data_dir), d)
        return TouchdownConfig.from_dict(copy.deepcopy(d))
    except (TypeError, ValueError) as e:
        raise HTTPException(422, str(e)) from e


@router.get("/worlds")
def worlds():
    """Planet profiles, including what each module does and doesn't simulate."""
    return [w.to_dict() for w in WORLDS.values()]


@router.post("/touchdown/preflight")
def touchdown_preflight(req: PreflightRequest):
    return preflight(_config_from(req))


class ValueRequest(BaseModel):
    mission_cost_usd: float = Field(100e6, gt=0)
    cost_per_kg_usd: float = Field(1.2e6, ge=0, description="cost to deliver 1 kg to the surface")
    added_mass_kg: float = Field(0.0, ge=0, description="hardware added for ASTRA (0 for software-only features)")
    p_baseline: float | None = Field(None, ge=0, le=1)
    p_astra: float | None = Field(None, ge=0, le=1)
    descent_delta_v: float = Field(2000.0, gt=0)
    isp: float = Field(300.0, gt=0)


@router.post("/analysis/value")
def analysis_value(req: ValueRequest):
    """Expected value of ASTRA vs its mass cost. Without explicit success rates, uses the lying-sensor evidence
    dataset (monitor on vs off)."""
    from experiments.analysis.value import evidence_success_rates, mission_value
    from backend.core.config import ROOT
    ev = None
    pb, pa = req.p_baseline, req.p_astra
    if pb is None or pa is None:
        ev = evidence_success_rates(ROOT / "data" / "sensor_drift_dataset" / "summary.json")
        if ev is None:
            raise HTTPException(422, "give p_baseline and p_astra (no evidence dataset found)")
        pb = ev["p_baseline"] if pb is None else pb
        pa = ev["p_astra"] if pa is None else pa
    out = mission_value(req.mission_cost_usd, req.cost_per_kg_usd, req.added_mass_kg, pb, pa, req.descent_delta_v, req.isp)
    out["inputs"] = {**req.model_dump(), "p_baseline": pb, "p_astra": pa}
    out["evidence"] = ev
    return out


class ScheduledFaultIn(BaseModel):
    channel: str = Field(..., description="sensor channel, e.g. altimeter, velocimeter, position, imu_gyro")
    kind: str = Field("drift", description="drift | dropout | degradation")
    trigger: str = Field("time", description="time (seconds) | agl (metres above ground, fires on the way down)")
    at: float = Field(0.0, ge=0.0)
    value: float = Field(0.5, description="drift rate per second, or degradation factor >= 1")
    axis: int | None = Field(None, ge=0, le=2)
    duration: float | None = Field(None, gt=0.0, description="seconds until the fault clears (None = permanent)")


def _touchdown_session():
    from backend.orchestration.session import manager
    s = manager.get("touchdown")
    if s is None:
        raise HTTPException(404, "configure the touchdown module first")
    return s


@router.get("/touchdown/faults/schedule")
def get_fault_schedule():
    s = _touchdown_session()
    with s.lock:
        return s.mission.faults.snapshot()


@router.post("/touchdown/faults/schedule")
def add_scheduled_fault(req: ScheduledFaultIn):
    """Add a fault to the live mission's schedule (fires when its trigger is met). To make a schedule part of the
    configuration itself, pass `fault_schedule` in the touchdown config or preset overrides."""
    s = _touchdown_session()
    with s.lock:
        try:
            new = ScheduledFault(**req.model_dump())
            problem = schedule_conflict(s.mission.faults.entries, new, now=s.mission.t)
            if problem:
                raise ValueError(problem)
            f = s.mission.faults.add(new)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return f.to_dict()
