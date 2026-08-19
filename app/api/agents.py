"""Agent 注册 API（M-A1）：声明式 spec 动态注册 + 已注册清单。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter()


class AgentSpecBody(BaseModel):
    """声明式 Agent 配置（两类模板）：
    - class 模板：{"name": "qa2", "class": "knowledge"}
    - prompt 模板：{"name": "spec_qa", "system_prompt": "...", "tools": ["check_spec"]}
    """
    name: str
    cls: str | None = None  # class 为 Python 保留字，API 字段用 cls
    system_prompt: str | None = None
    tools: list[str] | None = None
    max_rounds: int = 5


@router.get("/agents")
async def list_agents(request: Request):
    return _svc(request).list_agents()


@router.post("/agents", status_code=201)
async def register_agent(body: AgentSpecBody, request: Request):
    svc = _svc(request)
    spec = {"name": body.name, "max_rounds": body.max_rounds}
    if body.cls:
        spec["class"] = body.cls
    if body.system_prompt:
        spec["system_prompt"] = body.system_prompt
    if body.tools:
        spec["tools"] = body.tools
    try:
        name = svc.register_agent(spec)
    except (ValueError, KeyError, RuntimeError) as e:
        raise HTTPException(422, str(e)) from e
    return {"name": name}


def _svc(request: Request):
    svc = request.app.state.tasks
    if getattr(svc, "factory", None) is None:
        raise HTTPException(503, "agent factory not configured")
    return svc
