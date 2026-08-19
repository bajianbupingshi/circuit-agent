"""健康检查：ngspice 可执行 / LLM 配置存在 / DB 可写。"""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Request
from circuit_agent.config import get_settings

router = APIRouter()


@router.get("/healthz")
async def healthz(request: Request):
    settings = get_settings()
    ngspice = settings.ngspice_bin
    ngspice_ok = bool(shutil.which(ngspice) or (Path(ngspice).exists() and ngspice))

    llm_ok = bool(settings.llm_model and (
        (settings.llm_provider == "openai" and settings.openai_api_key.get_secret_value())
        or (settings.llm_provider == "anthropic" and settings.anthropic_api_key.get_secret_value())
    ))

    db = request.app.state.db
    try:
        db.execute("CREATE TABLE IF NOT EXISTS _health_probe(id INTEGER PRIMARY KEY)")
        db.execute("DROP TABLE _health_probe")
        db_ok = True
    except Exception:
        db_ok = False

    healthy = ngspice_ok and llm_ok and db_ok
    return {
        "status": "ok" if healthy else "degraded",
        "checks": {"ngspice": ngspice_ok, "llm_config": llm_ok, "db_writable": db_ok},
    }
