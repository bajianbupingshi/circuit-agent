"""M-A4 Marketplace API：目录浏览 / 一键导入 / 导入流水。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter()


class ImportBody(BaseModel):
    kind: str  # tool / scenario / agent
    name: str
    as_name: str | None = None  # 导入别名（场景改名入库 / Agent 改名注册 / 工具别名）


def _svc(request: Request):
    svc = getattr(request.app.state, "marketplace", None)
    if svc is None:
        raise HTTPException(503, "marketplace not configured")
    return svc


@router.get("/marketplace/catalog")
async def catalog(request: Request):
    """模板目录：工具（运行中注册表）+ 场景（DB+模板包）+ Agent 模板。"""
    return _svc(request).catalog()


@router.post("/marketplace/import", status_code=201)
async def import_item(body: ImportBody, request: Request):
    try:
        return _svc(request).import_item(body.kind, body.name, body.as_name)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except (ValueError, RuntimeError) as e:
        raise HTTPException(422, str(e)) from e


@router.get("/marketplace/installed")
async def installed(request: Request):
    """本次运行内的导入流水（POC 内存记录）。"""
    return {"installed": _svc(request).installed}
