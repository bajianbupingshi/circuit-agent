"""M-E1 统一元数据 API：设计对象清单 / 产物链关系图 / 单任务追溯。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()


def _svc(request: Request):
    svc = getattr(request.app.state, "metadata", None)
    if svc is None:
        raise HTTPException(503, "metadata service not configured")
    return svc


@router.get("/metadata/objects")
async def design_objects(request: Request):
    """设计对象清单：五表 + 产物文件 + 记忆文件的类型计数与关系类型。"""
    return _svc(request).design_objects()


@router.get("/metadata/graph")
async def graph(request: Request, task_limit: int = 50):
    """全库产物链关系图（nodes + edges）。"""
    return _svc(request).graph(task_limit=task_limit)


@router.get("/metadata/lineage/{task_id}")
async def lineage(task_id: str, request: Request):
    """单任务全链路追溯：task → steps → artifacts/tool_calls → scenario/memory。"""
    try:
        return _svc(request).lineage(task_id)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
