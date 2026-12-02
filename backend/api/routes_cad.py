"""Measure a CAD file. Nothing is saved: the file is read once, in a separate process, then deleted."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from simulation import cad

router = APIRouter(prefix="/api/cad", tags=["cad"])
_one_at_a_time = asyncio.Semaphore(1)


@router.post("/inspect")
async def inspect(request: Request, filename: str, up: str = "z", units: str | None = None, mass: float | None = None):
    """The request body is the file itself. `units` is needed only for STL, OBJ and PLY. `mass` [kg] is needed for inertia."""
    try:
        declared = int(request.headers.get("content-length") or 1)
    except ValueError as e:
        raise HTTPException(400, "The file size isn't valid.") from e
    try:
        cad.check_request(filename, declared, units, up, mass)
        data = bytearray()
        async for chunk in request.stream():            # stop early, even if the declared size was wrong
            data += chunk
            if len(data) > cad.MAX_BYTES:
                raise cad.CadError(f"The file is larger than {cad.MAX_BYTES // 1_000_000} MB.")
        async with _one_at_a_time:
            return await asyncio.to_thread(cad.inspect, filename, bytes(data), units, up, mass)
    except cad.CadError as e:
        raise HTTPException(422, str(e)) from e
