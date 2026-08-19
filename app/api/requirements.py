"""M-D2 需求模板 API：5 份模板清单 + 自然语言→规格抽取。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter()


def _svc(request: Request):
    svc = getattr(request.app.state, "requirements", None)
    if svc is None:
        raise HTTPException(503, "requirement service not configured")
    return svc


@router.get("/requirements/templates")
async def templates(request: Request):
    """5 份需求→规格模板（含示例需求与示例规格）。"""
    return {"templates": _svc(request).templates()}


class ExtractBody(BaseModel):
    text: str
    template_id: str | None = None


@router.post("/requirements/extract")
async def extract(body: ExtractBody, request: Request):
    """自然语言需求 → 结构化规格（模板匹配 + LLM 少样本抽取 + 字段校验）。"""
    try:
        return _svc(request).extract(body.text, body.template_id)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
