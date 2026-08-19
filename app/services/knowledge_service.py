"""KnowledgeService（M-A2）：文档上传/索引/检索 + 检索质量评估（命中率）。

- 语料目录 data/docs（正式语料，服务启动即索引）；
- 基准查询集 data/golden/kb_benchmark.json：[{query, expect_doc}]；
- 命中 = 期望文档出现在 top-k 检索结果中。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from circuit_agent.knowledge.indexer import KnowledgeIndex

log = logging.getLogger("app.knowledge")

_ROOT = Path(__file__).resolve().parents[2]
_BENCHMARK_PATH = _ROOT / "data" / "golden" / "kb_benchmark.json"


class KnowledgeService:
    def __init__(self, docs_dir: str | Path, benchmark_path: str | Path | None = None):
        self.docs_dir = Path(docs_dir)
        self.benchmark_path = Path(benchmark_path) if benchmark_path else _BENCHMARK_PATH
        self.index = KnowledgeIndex()
        self.load_corpus()

    # ------------------------------------------------------------- 语料
    def load_corpus(self) -> int:
        """索引 docs_dir 下全部 md/txt/log 文档，返回文档数。"""
        if not self.docs_dir.exists():
            return 0
        count = 0
        for f in sorted(self.docs_dir.rglob("*")):
            if f.suffix.lower() not in {".md", ".txt", ".log"}:
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="ignore")
            except OSError as e:
                log.warning("skip unreadable doc %s: %s", f, e)
                continue
            self.index.register(f.name, text, source=str(f))
            count += 1
        log.info("knowledge corpus indexed: %s docs from %s", count, self.docs_dir)
        return count

    def upload(self, name: str, text: str, persist: bool = True) -> int:
        """上传文档：切块入索引；persist=True 时落盘语料目录。"""
        if "/" in name or "\\" in name or ".." in name:
            raise ValueError(f"invalid doc name: {name!r}")
        if not name.lower().endswith((".md", ".txt", ".log")):
            name = f"{name}.md"
        if persist:
            self.docs_dir.mkdir(parents=True, exist_ok=True)
            (self.docs_dir / name).write_text(text, encoding="utf-8")
        return self.index.register(name, text, source=str(self.docs_dir / name))

    def list_docs(self) -> list[dict]:
        return [
            {"name": d.name, "source": d.source, "chunks": len(d.chunks)}
            for d in sorted(self.index.docs.values(), key=lambda d: d.name)
        ]

    def search(self, query: str, k: int = 5) -> list[dict]:
        return [c.to_dict() for c in self.index.search(query, k)]

    # ------------------------------------------------------------- 命中率
    def load_benchmark(self) -> list[dict]:
        if not self.benchmark_path.exists():
            return []
        data = json.loads(self.benchmark_path.read_text(encoding="utf-8"))
        return [b for b in data if b.get("query") and b.get("expect_doc")]

    def hit_rate(self, k: int = 5) -> dict:
        """基准查询集逐条评估：命中率 = 命中条数 / 总条数。"""
        rows = []
        hits = 0
        for b in self.load_benchmark():
            ok = self.index.hit(b["query"], b["expect_doc"], k=k)
            hits += int(ok)
            rows.append({"query": b["query"], "expect_doc": b["expect_doc"], "hit": ok})
        return {"k": k, "total": len(rows), "hits": hits,
                "rate": hits / len(rows) if rows else 0.0, "rows": rows}

    def write_hit_rate_report(self, path: str | Path, k: int = 5) -> Path:
        result = self.hit_rate(k=k)
        lines = [
            "# M-A2 知识库检索命中率报告",
            "",
            f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}，"
            f"语料 {len(self.index.docs)} 篇（{self.docs_dir}）",
            f"- 检索：TF 打分 top-{k}，命中 = 期望文档出现在 top-{k}",
            "",
            f"**命中率：{result['hits']}/{result['total']} = {result['rate']:.0%}**",
            "",
            "| 查询 | 期望文档 | 命中 |",
            "|---|---|---|",
        ]
        for r in result["rows"]:
            lines.append(f"| {r['query']} | {r['expect_doc']} | {'✅' if r['hit'] else '❌'} |")
        lines += [
            "",
            "> 复现：`py -3.12 scripts\\kb_hit_rate.py` 或 GET /api/kb/hit-rate",
        ]
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")
        return path
