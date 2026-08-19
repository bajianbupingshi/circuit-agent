"""知识 Agent：基于 RAG 检索 PDK/工艺文档/设计规范。"""
from __future__ import annotations

from .base import BaseAgent


class KnowledgeAgent(BaseAgent):
    name = "knowledge"

    async def run(self, step, context: dict):
        query = context.get("query") or step.description or context.get("task", "")
        docs = self.memory.retrieve_docs(query, k=5)
        return {"query": query, "docs": [d.to_dict() for d in docs] if docs else []}
