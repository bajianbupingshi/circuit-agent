"""任务路由：CRUD / 审批 / 取消 / SSE 事件流。"""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

router = APIRouter()

_TERMINAL_EVENTS = {"task_done", "task_failed", "task_cancelled"}
_TERMINAL_STATUS = {"done", "failed", "cancelled"}


class CreateTaskBody(BaseModel):
    request: str
    project: str = "default"  # M-B3：同项目任务共享会话工作记忆


class RejectBody(BaseModel):
    reason: str = ""


def _svc(request: Request):
    return request.app.state.tasks


def _db(request: Request):
    return request.app.state.db


@router.post("/tasks", status_code=201)
async def create_task(body: CreateTaskBody, request: Request):
    task_id = _svc(request).create_task(body.request, body.project)
    return {"id": task_id}


@router.get("/tasks")
async def list_tasks(request: Request, status: str | None = None):
    return _svc(request).list_tasks(status)


@router.get("/tasks/{task_id}")
async def get_task(task_id: str, request: Request):
    task = _svc(request).get_task(task_id)
    if task is None:
        raise HTTPException(404, "task not found")
    return task


@router.post("/tasks/{task_id}/approve")
async def approve_task(task_id: str, request: Request):
    if not _svc(request).approve(task_id):
        raise HTTPException(409, "task is not waiting for approval")
    return {"ok": True}


@router.post("/tasks/{task_id}/reject")
async def reject_task(task_id: str, request: Request, body: RejectBody | None = None):
    if not _svc(request).reject(task_id, body.reason if body else ""):
        raise HTTPException(409, "task is not waiting for approval")
    return {"ok": True}


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request):
    if not _svc(request).cancel(task_id):
        raise HTTPException(409, "task is not cancellable (finished or unknown)")
    return {"ok": True}


@router.get("/tasks/{task_id}/events")
async def task_events(task_id: str, request: Request):
    """SSE 实时事件流。断线恢复：前端重拉 GET /api/tasks/{id} 后重开 EventSource
    （服务端补发进程内 backlog，不落库重放——v3 精简决策）。"""
    svc = _svc(request)
    if svc.get_task(task_id) is None:
        raise HTTPException(404, "task not found")

    async def gen():
        q = svc.subscribe(task_id)
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=5.0)
                    yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    if ev["type"] in _TERMINAL_EVENTS:
                        break
                except asyncio.TimeoutError:
                    row = svc.db.query_one("SELECT status FROM tasks WHERE id=?", (task_id,))
                    if row and row["status"] in _TERMINAL_STATUS:
                        break
                    yield ": keepalive\n\n"
        finally:
            svc.unsubscribe(task_id, q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/tasks/{task_id}/tool-calls")
async def task_tool_calls(task_id: str, request: Request):
    """工具调用审计（M-B1：协议化调用全量入库）。"""
    if _svc(request).get_task(task_id) is None:
        raise HTTPException(404, "task not found")
    rows = _db(request).query(
        "SELECT id, tool, args_json, ok, latency_ms, result_summary, error, created_at"
        " FROM tool_calls WHERE task_id=? ORDER BY id",
        (task_id,),
    )
    for r in rows:
        r["args"] = json.loads(r.pop("args_json"))
        r["ok"] = bool(r["ok"])
    return rows


@router.get("/scenarios")
async def list_scenarios(request: Request):
    from app.db.scenarios import list_scenarios as _list

    rows = _list(_db(request))
    return [
        {"name": r["name"], "analysis": r["analysis"], "corner": r["corner"], "active": bool(r["active"]),
         "spec": r["spec"], "theory": r["theory"]}
        for r in rows
    ]
