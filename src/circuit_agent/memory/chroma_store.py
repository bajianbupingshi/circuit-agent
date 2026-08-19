"""Chroma 向量库实现（可选依赖）。"""
from __future__ import annotations

from ..config import get_settings
from ..knowledge.models import DocChunk


class ChromaStore:
    def __init__(self):
        try:
            import chromadb
        except ImportError as e:
            raise ImportError("chromadb 未安装：pip install -e '.[rag]'") from e
        self.client = chromadb.PersistentClient(path=get_settings().chroma_dir)
        self.collection = self.client.get_or_create_collection("eda_docs")

    def add(self, chunks: list[DocChunk]) -> None:
        """upsert：同一目录重复索引不会因 ID 冲突报错。"""
        if not chunks:
            return
        self.collection.upsert(
            ids=[f"{c.source}#{i}" for i, c in enumerate(chunks)],
            documents=[c.text for c in chunks],
            metadatas=[{"source": c.source, **c.metadata} for c in chunks],
        )

    def query(self, query: str, k: int = 5) -> list[DocChunk]:
        res = self.collection.query(query_texts=[query], n_results=k)
        docs = res.get("documents") or []
        metas = res.get("metadatas") or []
        chunks: list[DocChunk] = []
        if not docs:
            return chunks
        for i, doc in enumerate(docs[0]):
            meta = (metas[0][i] if metas and i < len(metas[0]) else {}) or {}
            chunks.append(DocChunk(text=doc, source=meta.get("source", ""), metadata=meta))
        return chunks
