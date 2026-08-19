"""app：服务化层（API/服务/持久化/Web UI）。

依赖方向纪律：app → circuit_agent 单向；禁止 circuit_agent 反向 import app。
"""
