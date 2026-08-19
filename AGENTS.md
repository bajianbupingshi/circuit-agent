# AGENTS.md

## 项目

仿真电路领域 AI Agent 框架。Python 3.10+，源码在 `src/circuit_agent/`。

## 常用命令

```powershell
pip install -e ".[test]"        # 安装（含测试依赖）
pytest                          # 跑测试
python -m circuit_agent.cli --help
```

## 领域约定

- 仿真日志排错、测试台生成、规格比对、版图审查、PDK 查询：先加载 `.opencode/skills/` 下对应 skill。
- 工艺模型名/器件参数/规则数值必须查知识库（`data/docs/`），禁止编造。
- 长仿真走异步 job（`jobs/queue.py`），不阻塞等待。
- 仿真结论写入项目记忆 `data/memory/<project>.json`，故障案例写入 `data/memory/cases_*.json`。
- 新仿真工具（spectre/hspice 适配器）放在 `tools/eda/`，输出解析放 `tools/parsers/`。
