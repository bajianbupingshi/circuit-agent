"""任务模型与状态机：pending -> running -> done/failed/timeout/cancelled。"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from time import time
from typing import Any


class JobState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


TERMINAL = {JobState.DONE, JobState.FAILED, JobState.TIMEOUT, JobState.CANCELLED}


@dataclass
class Job:
    id: str
    kind: str
    payload: dict[str, Any]
    state: JobState = JobState.PENDING
    result: Any = None
    error: str | None = None
    created_at: float = field(default_factory=time)
    started_at: float | None = None
    finished_at: float | None = None

    @property
    def duration_s(self) -> float | None:
        if self.finished_at and self.started_at:
            return round(self.finished_at - self.started_at, 2)
        return None
