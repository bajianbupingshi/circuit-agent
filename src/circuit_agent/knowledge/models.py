"""知识库数据模型。"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DocChunk:
    text: str
    source: str
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"text": self.text, "source": self.source, "metadata": self.metadata}
