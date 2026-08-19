"""M-E2 连接器 API：连接器清单 / 拉取同步 / 合并关系图。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()


def _svc(request: Request):
    svc = getattr(request.app.state, "connectors", None)
    if svc is None:
        raise HTTPException(503, "connector service not configured")
    return svc


@router.get("/connectors")
async def connectors(request: Request):
    """连接器清单与已同步记录数。"""
    return {"connectors": _svc(request).status()}


@router.post("/connectors/sync")
async def sync(request: Request):
    """拉取全部连接器记录（模拟数据源；生产对接真实 EDA/PLM/ERP）。"""
    return {"synced": _svc(request).sync()}


@router.get("/connectors/graph")
async def graph(request: Request):
    """外部记录（EDA/PLM/ERP）+ 元数据产物链合并关系图。"""
    return _svc(request).graph()
