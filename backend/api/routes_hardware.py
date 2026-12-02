"""Endpoints for a hardware fault panel (ESP32 / Wokwi). Plain HTTP JSON so a microcontroller can call it."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.orchestration.hardware import bridge
from backend.orchestration.session import manager

router = APIRouter(prefix="/api/hardware", tags=["hardware"])


class FaultCommand(BaseModel):
    channel: str
    kind: str = Field("drift", description="drift | dropout | degradation | clear")
    value: float | bool | None = Field(None, description="drift rate per s, dropout on/off, degradation factor >= 1")
    axis: int | None = Field(None, ge=0, le=2)


class HardwarePacket(BaseModel):
    device_id: str = Field(..., min_length=1, max_length=40, pattern=r"^[A-Za-z0-9 ._\-]+$")
    faults: list[FaultCommand] = Field(default_factory=list, max_length=12, description="empty list = heartbeat only")
    boot_id: str | None = Field(None, max_length=32, description="a new random value each time the panel starts")
    seq: int | None = Field(None, ge=0, description="goes up with every message; repeated and old ones are ignored")
    run: str | None = Field(None, max_length=16, description="mission id from the last reply; commands for an older mission are ignored")


def _session():
    s = manager.get("touchdown")
    if s is None or getattr(s, "mission", None) is None:
        raise HTTPException(404, "configure the touchdown module first")
    return s


@router.post("/ingest")
def ingest(pkt: HardwarePacket):
    s = _session()
    bridge.start_watchdog(lambda: manager.get("touchdown"))
    with s.lock:
        try:
            return bridge.ingest(s.mission, pkt.device_id, [f.model_dump() for f in pkt.faults],
                                 pkt.boot_id, pkt.seq, pkt.run)
        except (TypeError, ValueError, KeyError) as e:
            raise HTTPException(422, str(e)) from e


@router.get("/status")
def status():
    return {"timeout_s": bridge.timeout_s, "devices": bridge.status()}
