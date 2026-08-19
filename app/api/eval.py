"""回归评估路由：触发跑批（后台）+ 批次详情轮询。"""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request

from app.services.eval_service import EvalInProgress

router = APIRouter()


@router.post("/eval/runs", status_code=202)
async def start_eval_run(request: Request):
    svc = request.app.state.eval
    try:
        run_id = await svc.start_run()
    except EvalInProgress:
        raise HTTPException(409, "eval run already in progress")
    return {"id": run_id}


@router.get("/eval/runs/{run_id}")
async def get_eval_run(run_id: str, request: Request):
    row = request.app.state.db.query_one("SELECT * FROM eval_runs WHERE id=?", (run_id,))
    if row is None:
        raise HTTPException(404, "eval run not found")
    try:
        results = json.loads(row["results_json"])
    except (TypeError, json.JSONDecodeError):
        results = []
    return {
        "id": row["id"],
        "results": results,
        "report_path": row["report_path"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }
