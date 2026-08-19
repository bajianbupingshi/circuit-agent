"""知识库索引器（M-A2）：文档切块 + CJK 兼容分词 + TF 打分检索。

中文查询无空格分词：CJK 段拆 2-gram，英文/数字按词切（与关键词检索
_memkeyword 口径不同——本索引面向平台 API 的命中率评估，分词必须先于打分）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import DocChunk

_WORD = re.compile(r"[a-z0-9_.]+")
_CJK = re.compile(r"[\u4e00-\u9fff]+")


def tokenize(text: str) -> list[str]:
    """英文/数字按词 + CJK 按 2-gram（单字 CJK 段保留整字）。"""
    low = text.lower()
    tokens = _WORD.findall(low)
    for seg in _CJK.findall(low):
        grams = [seg[i:i + 2] for i in range(len(seg) - 1)]
        tokens.extend(grams if grams else [seg])
    return tokens


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 80) -> list[str]:
    """按字符切块（保留段落边界优先：段落小于块大小时按段落聚合）。"""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return [text.strip()] if text.strip() else []
    chunks: list[str] = []
    current = ""
    for p in paragraphs:
        while len(p) > chunk_size:  # 超长段落强制切
            if current:
                chunks.append(current)
                current = ""
            chunks.append(p[:chunk_size])
            p = p[chunk_size - overlap:]
        if len(current) + len(p) + 1 <= chunk_size:
            current = f"{current}\n{p}" if current else p
        else:
            if current:
                chunks.append(current)
            current = p
    if current:
        chunks.append(current)
    return chunks


@dataclass
class IndexedDoc:
    name: str  # 文档名（如 sky130_device_models.md）
    source: str  # 完整路径或来源标识
    chunks: list[str] = field(default_factory=list)


class KnowledgeIndex:
    """倒排 TF 索引：register 后即可检索（进程内；语料正式化见 data/docs）。"""

    def __init__(self):
        self.docs: dict[str, IndexedDoc] = {}
        self._tf: dict[str, dict[str, int]] = {}  # token → {chunk_key: tf}
        self._chunk_doc: dict[str, str] = {}  # chunk_key → doc name

    def _chunk_key(self, doc: str, i: int) -> str:
        return f"{doc}::{i}"

    def register(self, name: str, text: str, source: str = "") -> int:
        """文档入索引（同名覆盖），返回切块数。"""
        self.remove(name)
        chunks = chunk_text(text)
        self.docs[name] = IndexedDoc(name, source or name, chunks)
        for i, chunk in enumerate(chunks):
            key = self._chunk_key(name, i)
            self._chunk_doc[key] = name
            tokens = tokenize(chunk)
            for tok in set(tokens):
                self._tf.setdefault(tok, {})[key] = tokens.count(tok)
        return len(chunks)

    def remove(self, name: str) -> None:
        if name not in self.docs:
            return
        del self.docs[name]
        for tok, postings in list(self._tf.items()):
            for key in [k for k in postings if self._chunk_doc.get(k) == name]:
                del postings[key]
            if not postings:
                del self._tf[tok]
        for key in [k for k, v in self._chunk_doc.items() if v == name]:
            del self._chunk_doc[key]

    def search(self, query: str, k: int = 5) -> list[DocChunk]:
        """TF 打分检索：score(chunk) = Σ_query_token tf(token, chunk)。"""
        scores: dict[str, int] = {}
        for tok in set(tokenize(query)):
            for key, tf in self._tf.get(tok, {}).items():
                scores[key] = scores.get(key, 0) + tf
        ranked = sorted(scores.items(), key=lambda x: -x[1])[:k]
        results = []
        for key, _score in ranked:
            doc_name = self._chunk_doc[key]
            doc = self.docs.get(doc_name)
            if doc is None:
                continue
            idx = int(key.split("::")[-1])
            results.append(DocChunk(text=doc.chunks[idx], source=doc.source,
                                    metadata={"doc": doc_name, "chunk": idx}))
        return results

    def hit(self, query: str, expect_doc: str, k: int = 5) -> bool:
        """命中率评估单元：期望文档是否出现在 top-k 结果中。"""
        return any(r.metadata.get("doc") == expect_doc for r in self.search(query, k))
