"""ASTRA FastAPI application. Run: uvicorn backend.api.main:app --reload"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager

import numpy as np
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from backend.api import routes_platform, routes_runs, routes_touchdown, websocket
from backend.core.config import VERSION, settings


class NumpyJSONResponse(JSONResponse):
    def render(self, content) -> bytes:
        return json.dumps(content, default=_np_default, allow_nan=False, separators=(",", ":")).encode()


def _np_default(o):
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.floating, np.integer, np.bool_)):
        return o.item()
    return str(o)


TAGS_METADATA = [
    {"name": "platform", "description": "Platform status, system diagnostics, and hardware telemetry."},
    {"name": "touchdown", "description": "Mars powered-descent 6-DOF simulation, EKF estimation, and guidance."},
    {"name": "rover", "description": "Mars rover surface navigation, terrain perception, and adaptive fault response."},
    {"name": "moon", "description": "Lunar module landing simulation with Apollo-style P64/P66 guidance."},
    {"name": "experiments", "description": "Matched-seed batch experiment execution and statistical hypothesis tests."},
]


def _mark_orphaned_batches():
    """A batch marked 'running' cannot be alive when the API process (its parent) has just started:
    mark it 'interrupted' so the UI shows it truthfully; completed trials are kept and it can be resumed."""
    try:
        from backend.database import models as M
        from backend.database.session import session_scope
        with session_scope() as s:
            for e in s.query(M.Experiment).filter(M.Experiment.status == "running"):
                e.status = "interrupted"
    except Exception:  # noqa: BLE001 - DB may be unavailable; status endpoint reports that
        pass


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _mark_orphaned_batches()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="ASTRA API", version=VERSION, default_response_class=NumpyJSONResponse, lifespan=_lifespan,
                  description="AI-Driven System for Touchdown & Rover Autonomy",
                  openapi_tags=TAGS_METADATA)
    # only ASTRA's own pages: the API has no login, so other websites mustn't be able to control it
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    for r in (routes_platform.router, routes_touchdown.router, routes_runs.router, websocket.router):
        app.include_router(r)
    try:
        from backend.api import routes_rover
        app.include_router(routes_rover.router)
    except ImportError:
        pass
    from backend.api import routes_moon
    app.include_router(routes_moon.router)
    from backend.api import routes_analysis, routes_cad, routes_hardware, routes_missions, routes_presets, routes_report_card, routes_tuning
    app.include_router(routes_presets.router)
    app.include_router(routes_analysis.router)
    app.include_router(routes_report_card.router)
    app.include_router(routes_cad.router)
    app.include_router(routes_tuning.router)
    app.include_router(routes_missions.router)
    app.include_router(routes_hardware.router)
    try:
        from backend.api import routes_experiments
        app.include_router(routes_experiments.router)
    except ImportError:
        pass
    @app.get("/")
    def root():
        return {
            "name": "ASTRA API",
            "version": VERSION,
            "status": "running",
            "docs": "/docs",
            "frontend": "http://localhost:5173",
            "platform_status": "/api/platform/status",
        }

    return app


app = create_app()
