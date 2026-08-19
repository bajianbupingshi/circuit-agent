"""LLM 客户端抽象：统一 provider 差异，支持同步/异步、成本统计。"""
from __future__ import annotations

import base64
import json
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings, get_settings

MODEL_CACHE: dict[str, "LLMClient"] = {}
_MODEL_CACHE_LOCK = threading.Lock()


@dataclass
class LLMResponse:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    # function-calling：模型选择的工具调用 [{"id", "name", "arguments": dict}]
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class LLMError(RuntimeError):
    """LLM 调用失败（保留 provider 返回的状态码与响应体摘要）。"""


def image_message(text: str, image_path: str | Path, provider: str = "openai") -> dict:
    """构造多模态 user 消息：图片内容块随消息数组原样透传给视觉模型（M-D1 前置）。

    - openai 兼容层（含 Gemini/DeepSeek 的 OpenAI 端点）：image_url + data URL；
    - anthropic：image + base64 source。
    客户端 payload 直接携带 messages，内容块格式由各 provider 协议定义。
    """
    data = base64.b64encode(Path(image_path).read_bytes()).decode()
    if provider == "anthropic":
        blocks = [
            {"type": "text", "text": text},
            {"type": "image", "source": {
                "type": "base64", "media_type": "image/png", "data": data,
            }},
        ]
    else:
        blocks = [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}},
        ]
    return {"role": "user", "content": blocks}


@dataclass
class UsageStats:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    total_latency_ms: float = 0.0
    errors: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def record(self, resp: LLMResponse, error: bool = False) -> None:
        with self._lock:
            self.calls += 1
            if error:
                self.errors += 1
                return
            self.prompt_tokens += resp.prompt_tokens
            self.completion_tokens += resp.completion_tokens
            self.cost_usd += resp.cost_usd
            self.total_latency_ms += resp.latency_ms
            if len(self.history) < 1000:
                self.history.append(
                    {"model": resp.model, "latency_ms": resp.latency_ms, "cost_usd": resp.cost_usd}
                )


# 参考价 $/1M tokens
PRICING: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5": (0.8, 4.0),
    "gpt-4o": (2.5, 10.0),
    "gpt-4o-mini": (0.15, 0.6),
    "deepseek-chat": (0.27, 1.1),
}


class LLMClient(ABC):
    def __init__(self, model: str, settings: Settings):
        self.model = model
        self.settings = settings
        self.stats = UsageStats()
        # 连接池复用，避免每次请求新建连接
        self._http = httpx.Client(timeout=120)

    @abstractmethod
    def complete(self, messages: list[dict[str, Any]], **kwargs) -> LLMResponse: ...

    def stream(self, messages: list[dict[str, Any]], **kwargs) -> Any:
        """流式输出：yield 文本增量（子类按 provider SSE 协议解析）。"""
        raise NotImplementedError("streaming 尚未实现")

    def close(self) -> None:
        self._http.close()

    def _http_error(self, provider: str, exc: httpx.HTTPStatusError) -> LLMError:
        return LLMError(
            f"{provider} HTTP {exc.response.status_code}: {exc.response.text[:500]}"
        )

    def _cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        in_p, out_p = PRICING.get(self.model, (0.0, 0.0))
        return (prompt_tokens * in_p + completion_tokens * out_p) / 1_000_000


def _openai_tools_to_anthropic(tools: list[dict]) -> list[dict]:
    """OpenAI tools 格式 → Anthropic tools 格式（function.name/description/parameters）。"""
    out = []
    for t in tools:
        f = t.get("function", t)
        out.append({
            "name": f.get("name", ""),
            "description": f.get("description", ""),
            "input_schema": f.get("parameters", {"type": "object"}),
        })
    return out


class AnthropicClient(LLMClient):
    provider = "anthropic"

    def complete(self, messages: list[dict[str, Any]], **kwargs) -> LLMResponse:
        start = time.perf_counter()
        tools = kwargs.pop("tools", None)
        payload = {
            "model": self.model,
            "max_tokens": kwargs.pop("max_tokens", 4096),
            "messages": messages,
            **kwargs,
        }
        if tools:
            payload["tools"] = _openai_tools_to_anthropic(tools)
        try:
            resp = self._http.post(
                f"{self.settings.anthropic_base_url.rstrip('/')}/v1/messages",
                json=payload,
                headers={
                    "x-api-key": self.settings.anthropic_api_key.get_secret_value(),
                    "anthropic-version": "2023-06-01",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            # content 数组可能混有 tool_use/tool_result 等非文本块
            text = "".join(
                b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text"
            )
            tool_calls = [
                {"id": b.get("id", ""), "name": b.get("name", ""), "arguments": b.get("input") or {}}
                for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "tool_use"
            ]
            usage = data.get("usage") or {}
            out = LLMResponse(
                text=text,
                model=self.model,
                prompt_tokens=usage.get("input_tokens", 0) or 0,
                completion_tokens=usage.get("output_tokens", 0) or 0,
                latency_ms=(time.perf_counter() - start) * 1000,
                tool_calls=tool_calls,
            )
            out.cost_usd = self._cost(out.prompt_tokens, out.completion_tokens)
            self.stats.record(out)
            return out
        except httpx.HTTPStatusError as e:
            self.stats.record(LLMResponse("", self.model), error=True)
            raise self._http_error(self.provider, e) from e
        except Exception:
            self.stats.record(LLMResponse("", self.model), error=True)
            raise


    def stream(self, messages: list[dict[str, Any]], **kwargs) -> Any:
        """Anthropic 流式：SSE 事件 content_block_delta → text_delta 增量。"""
        payload = {
            "model": self.model,
            "max_tokens": kwargs.pop("max_tokens", 4096),
            "messages": messages,
            "stream": True,
            **kwargs,
        }
        with self._http.stream(
            "POST",
            f"{self.settings.anthropic_base_url.rstrip('/')}/v1/messages",
            json=payload,
            headers={
                "x-api-key": self.settings.anthropic_api_key.get_secret_value(),
                "anthropic-version": "2023-06-01",
            },
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = json.loads(line[len("data:"):].strip())
                if data.get("type") == "content_block_delta":
                    delta = data.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        yield delta["text"]


class OpenAICompatClient(LLMClient):
    provider = "openai"

    def complete(self, messages: list[dict[str, Any]], **kwargs) -> LLMResponse:
        start = time.perf_counter()
        payload = {"model": self.model, "messages": messages, **kwargs}
        try:
            resp = self._http.post(
                f"{self.settings.openai_base_url.rstrip('/')}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {self.settings.openai_api_key.get_secret_value()}"},
            )
            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                raise LLMError(f"{self.provider} returned empty choices: {str(data)[:300]}")
            msg = choices[0].get("message") or {}
            content = msg.get("content") or ""
            usage = data.get("usage") or {}
            tool_calls = []
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {"_raw_arguments": fn.get("arguments")}
                tool_calls.append({"id": tc.get("id", ""), "name": fn.get("name", ""), "arguments": args})
            out = LLMResponse(
                text=content,
                model=self.model,
                prompt_tokens=usage.get("prompt_tokens", 0) or 0,
                completion_tokens=usage.get("completion_tokens", 0) or 0,
                latency_ms=(time.perf_counter() - start) * 1000,
                tool_calls=tool_calls,
            )
            out.cost_usd = self._cost(out.prompt_tokens, out.completion_tokens)
            self.stats.record(out)
            return out
        except httpx.HTTPStatusError as e:
            self.stats.record(LLMResponse("", self.model), error=True)
            raise self._http_error(self.provider, e) from e
        except Exception:
            self.stats.record(LLMResponse("", self.model), error=True)
            raise


    def stream(self, messages: list[dict[str, Any]], **kwargs) -> Any:
        """OpenAI 兼容流式：choices[].delta.content 增量。"""
        payload = {"model": self.model, "messages": messages, "stream": True, **kwargs}
        with self._http.stream(
            "POST",
            f"{self.settings.openai_base_url.rstrip('/')}/chat/completions",
            json=payload,
            headers={"Authorization": f"Bearer {self.settings.openai_api_key.get_secret_value()}"},
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line.startswith("data:"):
                    continue
                body = line[len("data:"):].strip()
                if body == "[DONE]":
                    break
                data = json.loads(body)
                for choice in data.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        yield delta["content"]


def get_llm(model: str | None = None, settings: Settings | None = None) -> LLMClient:
    settings = settings or get_settings()
    model = model or (f"{settings.llm_provider}/{settings.llm_model}" if settings.llm_model else f"{settings.llm_provider}/default")
    with _MODEL_CACHE_LOCK:
        client = MODEL_CACHE.get(model)
        if client is None:
            provider, _, name = model.partition("/")
            if provider == "anthropic":
                client = AnthropicClient(name or "claude-sonnet-4-6", settings)
            else:
                client = OpenAICompatClient(name or "gpt-4o-mini", settings)
            MODEL_CACHE[model] = client
        return client


def clear_model_cache() -> None:
    """清空 client 缓存（轮换 API Key / 切换 base_url 后调用）。"""
    with _MODEL_CACHE_LOCK:
        MODEL_CACHE.clear()
