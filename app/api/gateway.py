"""M-A3 网关 API：健康检查 / 成本配额报表 / LLM 流式 SSE。"""
from __future__ import annotations

import asyncio
import json
import threading

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

router = APIRouter()


class ChatStreamBody(BaseModel):
    messages: list[dict]
    task_type: str | None = None  # plan/review → 快模型，debug → 强模型（路由策略）
    model: str | None = None


def _gw(request: Request):
    gw = getattr(request.app.state, "gateway", None)
    if gw is None:
        raise HTTPException(503, "gateway not configured")
    return gw


@router.get("/gateway/health")
async def gateway_health(request: Request):
    return _gw(request).health()


@router.get("/gateway/cost")
async def gateway_cost(request: Request):
    """成本配额报表：全局用量 + 按 model 分解 + 任务路由策略。"""
    return _gw(request).cost_report()


@router.post("/gateway/chat/stream")
async def chat_stream(body: ChatStreamBody, request: Request):
    """LLM 流式输出（SSE）：data: {"delta": "..."} 逐增量推送，末帧 [DONE]。

    同步生成器跑在线程池，经线程安全队列桥接到事件循环（不阻塞 async 视图）。
    """
    gw = _gw(request)

    async def gen():
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()

        def producer():
            try:
                for delta in gw.stream(body.messages, task_type=body.task_type, model=body.model):
                    loop.call_soon_threadsafe(q.put_nowait, ("delta", delta))
            except Exception as e:
                loop.call_soon_threadsafe(q.put_nowait, ("error", str(e)))
            finally:
                loop.call_soon_threadsafe(q.put_nowait, ("done", None))

        threading.Thread(target=producer, daemon=True).start()
        while True:
            if await request.is_disconnected():
                break
            kind, payload = await q.get()
            if kind == "delta":
                yield f"data: {json.dumps({'delta': payload}, ensure_ascii=False)}\n\n"
            elif kind == "error":
                yield f"data: {json.dumps({'error': payload}, ensure_ascii=False)}\n\n"
                break
            else:
                yield "data: [DONE]\n\n"
                break

    return StreamingResponse(gen(), media_type="text/event-stream")
