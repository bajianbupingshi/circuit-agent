"""记忆存储抽象：JSON 项目记忆 + 案例库检索 + RAG 文档检索。"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from ..config import get_settings

log = logging.getLogger("circuit_agent.memory")


class MemoryStore:
    def __init__(self, base_dir: str | None = None):
        self.base_dir = Path(base_dir or get_settings().memory_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._index: dict[str, dict[str, object]] = {}
        self._chroma: object | None = None  # ChromaStore 实例缓存；False 表示不可用
        self._load()

    def _load(self) -> None:
        """启动时载入磁盘已有项目记忆（cases_*.json 属案例库，不并入）。"""
        for f in self.base_dir.glob("*.json"):
            if f.name.startswith("cases_"):
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict):
                self._index[f.stem] = data

    @staticmethod
    def _safe_project_id(project_id: str) -> str:
        """project_id 用作文件名：拒绝路径分隔符等遍历构造。"""
        name = Path(project_id).name
        if not name or name in (".", "..") or name != project_id:
            raise ValueError(f"invalid project_id: {project_id!r}")
        return name

    def _path(self, project_id: str) -> Path:
        return self.base_dir / f"{self._safe_project_id(project_id)}.json"

    def set(self, project_id: str, key: str, value: object) -> None:
        with self._lock:
            proj = self._index.setdefault(self._safe_project_id(project_id), {})
            proj[key] = value
            self._flush(project_id, proj)

    def get(self, project_id: str, key: str) -> object | None:
        with self._lock:
            proj = self._index.setdefault(self._safe_project_id(project_id), {})
            return proj.get(key)

    def all(self, project_id: str) -> dict:
        with self._lock:
            return self._index.setdefault(self._safe_project_id(project_id), {})

    def _flush(self, project_id: str, proj: dict) -> None:
        target = self._path(project_id)
        tmp = target.with_suffix(".json.tmp")
        try:
            # 临时文件 + 原子替换，避免进程中途崩溃损坏记忆文件
            tmp.write_text(json.dumps(proj, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(target)
        except OSError as e:
            log.warning("memory flush failed: %s", e)

    def search_cases(self, query: str, k: int = 3) -> list[dict]:
        """关键词匹配的故障案例检索（可替换为向量检索）。"""
        hits = []
        tokens = set(query.lower().split())
        for f in self.base_dir.glob("cases_*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for case in data.get("cases", []):
                hay = f"{case.get('type', '')} {case.get('symptom', '')} {case.get('root_cause', '')}".lower()
                score = len(tokens & set(hay.split()))
                if score > 0:
                    hits.append((score, case))
        hits.sort(key=lambda x: -x[0])
        return [h[1] for h in hits[:k]]

    def retrieve_docs(self, query: str, k: int = 5) -> list:
        if get_settings().vector_store == "chroma":
            if self._chroma is None:
                try:
                    from .chroma_store import ChromaStore

                    self._chroma = ChromaStore()
                except Exception as e:
                    log.warning("chroma unavailable, fallback to keyword (pip install -e '.[rag]'): %s", e)
                    self._chroma = False
            if self._chroma:
                try:
                    return self._chroma.query(query, k)
                except Exception as e:
                    log.warning("chroma query failed, fallback to keyword: %s", e)
        return self._keyword_docs(query, k)

    def _keyword_docs(self, query: str, k: int) -> list:
        from ..knowledge.models import DocChunk

        hits: list[tuple[int, DocChunk]] = []
        tokens = set(query.lower().split())
        docs_dir = Path(get_settings().docs_dir)
        if not docs_dir.exists():
            return []
        # 与 knowledge.indexer 保持一致：txt/md/log 均可检索
        files = [f for pattern in ("*.txt", "*.md", "*.log") for f in docs_dir.rglob(pattern)]
        for f in files:
            try:
                text = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            score = sum(text.lower().count(t) for t in tokens)
            if score:
                hits.append((score, DocChunk(text=text[:2000], source=str(f))))
        hits.sort(key=lambda x: -x[0])
        return [h[1] for h in hits[:k]]
