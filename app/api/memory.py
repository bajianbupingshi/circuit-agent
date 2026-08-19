"""记忆 API（M-B3）：会话工作记忆查询 + 项目结论/故障案例读取。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()


@router.get("/memory/{project_id}")
async def get_memory(project_id: str, request: Request):
    """三层记忆视图：会话事实（进程内）+ 项目结论 + 相关故障案例。"""
    svc = request.app.state.tasks
    memory = getattr(svc, "session", None)
    facts = memory.facts(project_id) if memory is not None else []

    conclusions: dict = {}
    cases: list = []
    store = getattr(svc, "_memory_store", None)
    if store is None:  # 生产装配经 build_task_service 时从 build_components 复用
        from circuit_agent.memory.store import MemoryStore

        store = MemoryStore()
        svc._memory_store = store
    try:
        conclusions = store.all(project_id)
        cases = store.search_cases(project_id, k=3)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    return {
        "project_id": project_id,
        "session_facts": facts,
        "conclusions": conclusions,
        "cases": cases,
    }


@router.post("/memory/{project_id}/conclusions")
async def set_conclusion(project_id: str, request: Request):
    """写入项目结论（落盘 data/memory/<project>.json）。"""
    body = await request.json()
    key = body.get("key")
    if not key:
        raise HTTPException(422, "key is required")
    svc = request.app.state.tasks
    store = getattr(svc, "_memory_store", None)
    if store is None:
        from circuit_agent.memory.store import MemoryStore

        store = MemoryStore()
        svc._memory_store = store
    try:
        store.set(project_id, key, body.get("value"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True, "key": key}


@router.get("/memory/{project_id}/context")
async def get_memory_context(project_id: str, request: Request):
    """规划上下文视角：同项目已答事实的压缩文本（二次提问注入 planner 的内容）。"""
    svc = request.app.state.tasks
    memory = getattr(svc, "session", None)
    if memory is None:
        raise HTTPException(404, "session memory not enabled")
    text = memory.context_for(project_id)
    return {"project_id": project_id, "context": text, "chars": len(text)}
