-- 001_init: v3 初始 schema（4 表，见 docs/design_full_agent.md §3.1）

-- tasks: 顶层 Agent 任务
CREATE TABLE IF NOT EXISTS tasks (
    id           TEXT PRIMARY KEY,
    user_request TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',  -- pending/running/waiting_approval/done/failed/cancelled
    plan_json    TEXT,
    result_json  TEXT,
    error        TEXT,
    created_at   TEXT NOT NULL,
    finished_at  TEXT
);

-- steps: 编排步骤（进度 + 审计）
CREATE TABLE IF NOT EXISTS steps (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     TEXT NOT NULL REFERENCES tasks(id),
    seq         INTEGER NOT NULL,
    name        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    input_json  TEXT,
    output_json TEXT,
    error       TEXT,
    started_at  TEXT,
    finished_at TEXT,
    UNIQUE (task_id, seq)
);

-- scenarios: 场景注册表（netlist_text 禁止绝对路径，PDK 引用用占位符，见 app/db/scenarios.py）
CREATE TABLE IF NOT EXISTS scenarios (
    name         TEXT PRIMARY KEY,
    analysis     TEXT NOT NULL,
    netlist_text TEXT NOT NULL,
    spec_json    TEXT NOT NULL,
    theory_json  TEXT NOT NULL,
    corner       TEXT NOT NULL DEFAULT 'tt',
    active       INTEGER NOT NULL DEFAULT 1
);

-- eval_runs: 回归批次（明细并入 results_json，单表存批次+明细）
CREATE TABLE IF NOT EXISTS eval_runs (
    id           TEXT PRIMARY KEY,
    results_json TEXT NOT NULL,
    report_path  TEXT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT
);
