"""AI 网关：模型路由、限流、成本配额、健康检查、响应缓存（M-C2）、熔断降级（M-C4）。"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

from ..config import get_settings
from .llm import LLMClient, LLMResponse, get_llm, UsageStats

log = logging.getLogger("circuit_agent.gateway")


@dataclass
class ModelRoute:
    name: str  # 必须带 provider 前缀，如 "anthropic/claude-sonnet-4-6"
    weight: int = 1
    fallback: list[str] | None = None


class LLMResponseCache:
    """LRU 响应缓存（M-C2）：key = hash(model + messages + kwargs)。

    命中返回 latency_ms=0 的副本，不计入成本（缓存不产生 token 费用）。
    """

    def __init__(self, maxsize: int = 256):
        self.maxsize = maxsize
        self._entries: OrderedDict[str, LLMResponse] = OrderedDict()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(model: str, messages: list[dict], kwargs: dict) -> str:
        payload = json.dumps([model, messages, sorted(kwargs.items())], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, key: str) -> LLMResponse | None:
        resp = self._entries.get(key)
        if resp is None:
            self.misses += 1
            return None
        self.hits += 1
        self._entries.move_to_end(key)
        cached = LLMResponse(**{**resp.__dict__, "latency_ms": 0.0})
        return cached

    def put(self, key: str, resp: LLMResponse) -> None:
        if self.maxsize <= 0:
            return
        self._entries[key] = resp
        self._entries.move_to_end(key)
        while len(self._entries) > self.maxsize:
            self._entries.popitem(last=False)

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0.0,
                "size": len(self._entries), "maxsize": self.maxsize}


class RateLimiter:
    def __init__(self, rpm: int):
        self.rpm = rpm
        self._timestamps: list[float] = []
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        now = time.monotonic()
        with self._lock:
            self._timestamps = [t for t in self._timestamps if now - t < 60]
            if len(self._timestamps) >= self.rpm:
                return False
            self._timestamps.append(now)
            return True


class CircuitBreaker:
    """熔断器（M-C4）：按 model 计连续失败。

    连续 threshold 次失败 → 熔断 cooldown_s 秒（期间调用被跳过，直接走 fallback）；
    冷却后半开允许一次试探：成功闭合，失败重新熔断。
    """

    def __init__(self, threshold: int = 5, cooldown_s: float = 60.0,
                 clock: Callable[[], float] = time.monotonic):
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self._clock = clock
        self._failures: dict[str, int] = {}
        self._opened_at: dict[str, float] = {}
        self._lock = threading.Lock()

    def allow(self, model: str) -> bool:
        with self._lock:
            opened = self._opened_at.get(model)
            if opened is None:
                return True
            return self._clock() - opened >= self.cooldown_s  # 冷却过 → 半开试探

    def record(self, model: str, ok: bool) -> None:
        with self._lock:
            if ok:
                self._failures[model] = 0
                self._opened_at.pop(model, None)
                return
            opened = self._opened_at.get(model)
            if opened is not None and self._clock() - opened >= self.cooldown_s:
                self._opened_at[model] = self._clock()  # 半开试探失败：重新熔断
                return
            n = self._failures.get(model, 0) + 1
            self._failures[model] = n
            if n >= self.threshold:
                self._opened_at[model] = self._clock()
                log.warning("circuit OPEN for %s after %s consecutive failures", model, n)

    def stats(self) -> dict:
        with self._lock:
            now = self._clock()
            open_models = {
                m: {"failures": self._failures.get(m, 0),
                     "open_for_s": round(now - t, 1)}
                for m, t in self._opened_at.items()
            }
            return {"threshold": self.threshold, "cooldown_s": self.cooldown_s,
                    "open": open_models,
                    "consecutive_failures": dict(self._failures)}


class Gateway:
    """统一入口：路由 + 限流 + 降级(fallback) + 全局成本统计。

    complete(messages, **kwargs) 与 LLMClient 接口兼容，可直接注入
    Planner/Agents，使限流与降级真正生效。

    M-A3：
    - task_routes 按任务类型路由（plan/review → 快模型，debug → 强模型）；
    - model_stats 按 model 独立计费，cost_report() 出成本配额报表；
    - stream() 流式透传 client.stream() 的文本增量。
    """

    # 任务类型 → 模型档位（strong=主路由，fast=快模型）；可被构造参数覆盖
    TASK_TIERS: dict[str, str] = {"plan": "fast", "review": "fast", "debug": "strong", "chat": "strong"}

    def __init__(self, routes: list[ModelRoute] | None = None, rpm: int = 60, cost_budget_usd: float = 0.0,
                 task_routes: dict[str, str] | None = None, enable_cache: bool = True,
                 cache_maxsize: int = 256, breaker_threshold: int = 5,
                 breaker_cooldown_s: float = 60.0):
        if routes is None:
            # 默认路由来自 .env（LLM_PROVIDER/LLM_MODEL），未配置模型时回退到内置默认
            s = get_settings()
            name = (
                f"{s.llm_provider}/{s.llm_model}"
                if s.llm_model
                else "anthropic/claude-sonnet-4-6"
            )
            routes = [ModelRoute(name)]
        self.routes = routes
        self._route_pool = [r for r in self.routes for _ in range(max(1, r.weight))]
        self._rr = 0
        self._rr_lock = threading.Lock()
        self.limiter = RateLimiter(rpm)
        self.breaker = CircuitBreaker(breaker_threshold, breaker_cooldown_s)
        self.cost_budget = cost_budget_usd
        self.global_stats = UsageStats()
        self.model_stats: dict[str, UsageStats] = {}
        self.task_routes = dict(task_routes or self._default_task_routes())
        self.cache = LLMResponseCache(cache_maxsize) if enable_cache else None

    def _default_task_routes(self) -> dict[str, str]:
        """任务类型 → model：主路由做 strong 档，同 provider 快模型做 fast 档。"""
        strong = self.routes[0].name
        provider, _, name = strong.partition("/")
        fast_name = {"claude-sonnet-4-6": "claude-haiku-4-5", "gpt-4o": "gpt-4o-mini"}.get(name, name)
        fast = f"{provider}/{fast_name}"
        return {t: (fast if tier == "fast" else strong) for t, tier in self.TASK_TIERS.items()}

    def route_for(self, task_type: str) -> str:
        """任务类型路由：plan/review → fast，debug/chat/未知 → strong（主路由）。"""
        return self.task_routes.get(task_type) or self.routes[0].name

    def complete_for(self, task_type: str, messages: list[dict], **kwargs):
        """按任务类型选模型后调用（M-A3 路由策略入口）。"""
        return self.complete(messages, model=self.route_for(task_type), **kwargs)

    def next_model(self) -> str:
        with self._rr_lock:
            model = self._route_pool[self._rr].name
            self._rr = (self._rr + 1) % len(self._route_pool)
            return model

    def _record(self, resp, model: str, error: bool = False) -> None:
        self.global_stats.record(resp, error=error)
        self.model_stats.setdefault(model, UsageStats()).record(resp, error=error)

    def complete(self, messages: list[dict], model: str | None = None, **kwargs):
        model = model or self.next_model()
        route = next((r for r in self.routes if r.name == model), None)
        # 未注册的 model 没有降级链，仅尝试主模型（不再 AttributeError）
        candidates = [model] + list(route.fallback or []) if route else [model]
        # M-C2 响应缓存：命中直接返回（latency=0，不产生 token 费用）
        if self.cache is not None:
            key = self.cache.key(model, messages, kwargs)
            cached = self.cache.get(key)
            if cached is not None:
                log.debug("cache hit for model %s", model)
                return cached
        last_exc: Exception | None = None
        for cand in candidates:
            # M-C4 熔断：打开状态直接跳过该候选（含 fallback 链尾也开时全跳）
            if not self.breaker.allow(cand):
                last_exc = RuntimeError(f"circuit open for {cand}")
                log.warning("circuit open, skipping %s", cand)
                continue
            if not self.limiter.acquire():
                last_exc = RuntimeError("rate limit exceeded")
                log.warning("gateway rate limited, skipping %s", cand)
                continue
            client: LLMClient = get_llm(cand)
            try:
                resp = client.complete(messages, **kwargs)
                self._record(resp, cand)
                self.breaker.record(cand, True)
                if self.cache is not None:
                    self.cache.put(key, resp)
                return resp
            except Exception as e:
                last_exc = e
                self._record(LLMResponse("", cand), cand, error=True)
                self.breaker.record(cand, False)
                log.warning("model %s failed: %s", cand, e)
                continue
        raise last_exc if last_exc is not None else RuntimeError("all models failed")

    def stream(self, messages: list[dict], task_type: str | None = None, model: str | None = None, **kwargs):
        """流式输出：yield 文本增量，结束后计入用量（M-A3 SSE 数据源）。"""
        model = model or (self.route_for(task_type) if task_type else self.next_model())
        if not self.breaker.allow(model):
            raise RuntimeError(f"circuit open for {model}")
        if not self.limiter.acquire():
            raise RuntimeError("rate limit exceeded")
        client: LLMClient = get_llm(model)
        start = time.perf_counter()
        chunks: list[str] = []
        try:
            for delta in client.stream(messages, **kwargs):
                chunks.append(delta)
                yield delta
        except Exception as e:
            self._record(LLMResponse("", model), model, error=True)
            self.breaker.record(model, False)
            raise
        resp = LLMResponse(
            text="".join(chunks), model=model,
            prompt_tokens=len(str(messages)) // 4,  # 无 usage 时按字符近似
            completion_tokens=sum(len(c) for c in chunks) // 4,
            latency_ms=(time.perf_counter() - start) * 1000,
        )
        self._record(resp, model)
        self.breaker.record(model, True)

    def check_budget(self) -> bool:
        return self.cost_budget <= 0 or self.global_stats.cost_usd <= self.cost_budget

    def cost_report(self) -> dict:
        """成本配额报表（M-A3）：全局用量 + 配额余量 + 按 model 分解。"""
        spent = self.global_stats.cost_usd
        per_model = {
            m: {
                "calls": s.calls, "errors": s.errors,
                "cost_usd": round(s.cost_usd, 6),
                "prompt_tokens": s.prompt_tokens, "completion_tokens": s.completion_tokens,
                "avg_latency_ms": round(s.total_latency_ms / max(1, s.calls), 1),
            }
            for m, s in sorted(self.model_stats.items())
        }
        return {
            "budget_usd": self.cost_budget,
            "spent_usd": round(spent, 6),
            "remaining_usd": round(self.cost_budget - spent, 6) if self.cost_budget > 0 else None,
            "over_budget": not self.check_budget(),
            "total": {
                "calls": self.global_stats.calls, "errors": self.global_stats.errors,
                "cost_usd": round(spent, 6),
                "avg_latency_ms": round(self.global_stats.total_latency_ms / max(1, self.global_stats.calls), 1),
            },
            "per_model": per_model,
            "task_routes": dict(self.task_routes),
            "cache": self.cache.stats() if self.cache is not None else None,
            "breaker": self.breaker.stats(),
        }

    def health(self) -> dict:
        return {
            "ok": self.check_budget(),
            "calls": self.global_stats.calls,
            "cost_usd": round(self.global_stats.cost_usd, 4),
            "errors": self.global_stats.errors,
            "avg_latency_ms": round(
                self.global_stats.total_latency_ms / max(1, self.global_stats.calls), 1
            ),
            "open_circuits": list(self.breaker.stats()["open"]),
        }
