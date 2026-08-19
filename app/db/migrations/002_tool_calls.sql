-- 002_tool_calls: 工具调用审计（M-B1 协议化：LLM/Agent 工具调用全量入库）
CREATE TABLE IF NOT EXISTS tool_calls (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id        TEXT NOT NULL DEFAULT '',
    tool           TEXT NOT NULL,
    args_json      TEXT NOT NULL,
    ok             INTEGER NOT NULL,
    latency_ms     REAL NOT NULL DEFAULT 0,
    result_summary TEXT,
    error          TEXT,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tool_calls_task ON tool_calls(task_id);
