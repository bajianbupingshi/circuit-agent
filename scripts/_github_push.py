"""一键初始化本地仓库并推送到 GitHub（无需系统 git，使用 dulwich）。"""
import json
import os
import sys
from pathlib import Path

import httpx

# 从环境变量或直接读取 .env 中获取 token（实际命令行传入）
TOKEN = os.environ.get("GITHUB_TOKEN")
if not TOKEN:
    print("ERROR: 请设置 GITHUB_TOKEN 环境变量")
    sys.exit(1)

REPO_NAME = "circuit-agent"
ROOT = Path(__file__).resolve().parents[1]
os.chdir(str(ROOT))

# ---------- 1. 获取 GitHub 用户名 ----------
headers = {"Authorization": f"token {TOKEN}", "Accept": "application/vnd.github+json"}
r = httpx.get("https://api.github.com/user", headers=headers)
r.raise_for_status()
username = r.json()["login"]
print(f"[1/4] GitHub 用户: {username}")

# ---------- 2. 创建仓库（若已存在则复用） ----------
repo_url = f"https://api.github.com/user/repos"
create_resp = httpx.post(
    repo_url,
    headers=headers,
    json={"name": REPO_NAME, "description": "仿真电路领域 AI Agent 框架（FastAPI+SSE+Human-in-the-loop+15 场景回归）", "private": False, "auto_init": False},
)
if create_resp.status_code == 422:
    print(f"[2/4] 仓库 {REPO_NAME} 已存在，复用")
else:
    create_resp.raise_for_status()
    print(f"[2/4] 仓库已创建: https://github.com/{username}/{REPO_NAME}")

remote_url = f"https://{TOKEN}@github.com/{username}/{REPO_NAME}.git"
public_url = f"https://github.com/{username}/{REPO_NAME}"

# ---------- 3. dulwich 初始化 + add + commit ----------
from dulwich import porcelain
from dulwich.repo import Repo

# 重新初始化（若已存在则打开）
repo_dir = ROOT / ".git"
if repo_dir.exists():
    repo = Repo(str(ROOT))
else:
    repo = Repo.init(str(ROOT))
print("[3/4] 本地仓库初始化完成")

# ---------- 4. add all & commit & push ----------
# porcelain.add 将所有文件加入暂存区（自动遵循 .gitignore）
porcelain.add(repo, str(ROOT))

# 写 commit
author = f"{username} <{username}@users.noreply.github.com>".encode()
commit_id = porcelain.commit(
    repo,
    message=b"feat: circuit-agent initial release",
    author=author,
    committer=author,
)
print(f"[3/4] 提交完成: {commit_id.decode()[:12]}")

# push
porcelain.push(repo, remote_url, b"refs/heads/master:refs/heads/main", force=True)
print(f"[4/4] 推送成功!")
print(f"\n仓库地址: {public_url}")
