"""知识库平台 API（M-A2）：文档上传 / 列表 / 检索 / 命中率。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter()


class UploadDocBody(BaseModel):
    name: str
    text: str
    persist: bool = True


def _kb(request: Request):
    return request.app.state.kb


@router.get("/kb/docs")
async def list_docs(request: Request):
    return _kb(request).list_docs()


@router.post("/kb/docs", status_code=201)
async def upload_doc(body: UploadDocBody, request: Request):
    try:
        chunks = _kb(request).upload(body.name, body.text, body.persist)
    except (ValueError, OSError) as e:
        raise HTTPException(422, str(e)) from e
    return {"name": body.name, "chunks": chunks}


@router.get("/kb/search")
async def search_docs(request: Request, q: str, k: int = 5):
    if not q.strip():
        raise HTTPException(422, "q is required")
    return {"query": q, "results": _kb(request).search(q, k)}


@router.get("/kb/hit-rate")
async def hit_rate(request: Request, k: int = 5):
    result = _kb(request).hit_rate(k)
    if result["total"] == 0:
        raise HTTPException(404, "benchmark not found (data/golden/kb_benchmark.json)")
    return result
