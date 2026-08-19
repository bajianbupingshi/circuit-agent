"""M2/M3 验收辅助：轮询任务状态直至终态/等待审批，可执行 approve。

用法:
  python scripts/poll_task.py <task_id>              # 轮询到 waiting_approval/终态
  python scripts/poll_task.py <task_id> approve      # approve 后继续轮询到终态
  python scripts/poll_task.py <task_id> reject 理由  # 驳回并轮询到终态
"""
import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8600"
TERMINAL = {"done", "failed", "cancelled"}


def get(path):
    return json.load(urllib.request.urlopen(BASE + path))


def post(path, body=None):
    data = json.dumps(body or {}).encode()
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req))


def main() -> int:
    task_id, action = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
    if action == "approve":
        print("approve:", post(f"/api/tasks/{task_id}/approve"))
    elif action == "reject":
        print("reject:", post(f"/api/tasks/{task_id}/reject", {"reason": sys.argv[3] if len(sys.argv) > 3 else ""}))

    for _ in range(120):
        d = get(f"/api/tasks/{task_id}")
        steps = [f"{s['name']}:{s['status']}" for s in d.get("steps", [])]
        print(d["status"], "|", " ".join(steps), flush=True)
        if d["status"] in TERMINAL or d["status"] == "waiting_approval":
            if d["status"] in TERMINAL and d.get("error"):
                print("error:", d["error"][:300])
            return 0
        time.sleep(2)
    return 1


if __name__ == "__main__":
    sys.exit(main())
