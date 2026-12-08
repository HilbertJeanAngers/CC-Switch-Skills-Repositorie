#!/usr/bin/env python3
"""一键把 MCP 服务端的改动发布到 git 真相源。

背景：notion-notes 等 MCP 已改为 `uv run <GitHub raw URL>` 远程执行，
本地不再保存运行副本，git 仓库的 main 分支就是唯一真相源。
所以改完 server.py 后必须 push 才生效——本脚本就是把这条链路固化下来。

用法：
  python publish_mcp.py -m "fix: notion_search 支持分页"
  python publish_mcp.py -m "..." --dry-run      # 只看会提交什么，不落地
  python publish_mcp.py -m "..." --no-db        # 只推 git，不回填 CC 数据库
  python publish_mcp.py -m "..." --repo <path>  # 手动指定真相源仓库根目录

流程：
  1. 列出 .mcp-servers/ 下的改动（含新增未跟踪文件）
  2. git add + commit + push
  3. 校验远端分支 HEAD == 本地 HEAD（证明 push 真成功、远端真指向这个提交）
  4. 若本次改动了 mcp.template.json → 回填 cc-switch.db 的 mcp_servers 表

退出码：0 成功 / 1 失败 / 2 无改动
"""

import argparse
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_REPO = SCRIPT_DIR.parents[1]
DEFAULT_DB = Path("C:/Users/123456/.cc-switch/cc-switch.db")
MCP_DIR = ".mcp-servers"
TEMPLATE_REL = ".mcp-servers/mcp.template.json"
TEMPLATE_SYNC_SCRIPT = SCRIPT_DIR / "sync_mcp_template.py"


def run(cmd, cwd, check=True):
    """执行命令，返回 CompletedProcess。失败即退出并打印原始输出。"""
    r = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and r.returncode != 0:
        print(f"!! 命令失败 (exit={r.returncode}): {' '.join(cmd)}")
        if r.stdout.strip():
            print("--- stdout ---\n" + r.stdout.strip())
        if r.stderr.strip():
            print("--- stderr ---\n" + r.stderr.strip())
        sys.exit(1)
    return r


def main():
    ap = argparse.ArgumentParser(description="发布 .mcp-servers 改动到 git 真相源")
    ap.add_argument("-m", "--message", required=True, help="commit message")
    ap.add_argument("--repo", default=str(DEFAULT_REPO), help="真相源仓库根目录")
    ap.add_argument("--branch", default=None, help="分支名（默认当前分支）")
    ap.add_argument("--remote", default="origin", help="远端名（默认 origin）")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="cc-switch.db 路径")
    ap.add_argument("--no-db", action="store_true", help="跳过 CC 数据库回填")
    ap.add_argument("--dry-run", action="store_true", help="只显示改动，不提交")
    args = ap.parse_args()

    root = Path(args.repo).resolve()
    if not (root / ".git").exists():
        print(f"!! 不是 git 仓库: {root}")
        sys.exit(1)

    branch = args.branch or run(["git", "rev-parse", "--abbrev-ref", "HEAD"], root).stdout.strip()
    print(f"仓库: {root}\n分支: {branch}")

    # 1. 收集改动
    status = run(["git", "status", "--porcelain", "--", MCP_DIR], root).stdout
    if not status.strip():
        print(f"\n{MCP_DIR}/ 下没有改动，无需发布。")
        sys.exit(2)

    print(f"\n=== {MCP_DIR}/ 待发布改动 ===")
    for line in status.rstrip().splitlines():
        print("  " + line)

    if args.dry_run:
        print("\n(dry-run，未提交任何内容)")
        return

    # 2. 提交并推送
    run(["git", "add", "-A", "--", MCP_DIR], root)
    staged = run(["git", "diff", "--cached", "--name-only", "--", MCP_DIR], root).stdout
    template_changed = TEMPLATE_REL in staged.replace("\\", "/")

    print("\n=== 已暂存 ===")
    print(run(["git", "diff", "--cached", "--stat", "--", MCP_DIR], root).stdout.strip())

    run(["git", "commit", "-m", args.message], root)
    local_head = run(["git", "rev-parse", "HEAD"], root).stdout.strip()
    print(f"\n提交: {local_head[:7]}")

    push = run(["git", "push", args.remote, branch], root, check=False)
    if push.returncode != 0:
        print("!! push 失败，改动只在本地，远程仍跑旧代码：")
        if push.stdout.strip():
            print(push.stdout.strip())
        if push.stderr.strip():
            print(push.stderr.strip())
        sys.exit(1)

    # 3. 校验远端确实指向这个提交
    ls = run(["git", "ls-remote", args.remote, f"refs/heads/{branch}"], root).stdout.strip()
    remote_head = ls.split()[0] if ls else ""
    if remote_head != local_head:
        print(f"!! 远端 HEAD 与本地不一致：远端={remote_head or '空'} 本地={local_head}")
        sys.exit(1)
    print(f"远端校验: {args.remote}/{branch} == {remote_head[:7]} ✓")

    # 4. 模板变动则回填数据库
    if template_changed and not args.no_db:
        print("\n=== mcp.template.json 有变动 → 回填 cc-switch.db ===")
        if not Path(args.db).exists():
            print(f"!! 数据库不存在，跳过: {args.db}")
        elif not TEMPLATE_SYNC_SCRIPT.exists():
            print(f"!! 找不到回填脚本，跳过: {TEMPLATE_SYNC_SCRIPT}")
        else:
            r = run(
                [
                    sys.executable,
                    str(TEMPLATE_SYNC_SCRIPT),
                    "apply",
                    "--db",
                    args.db,
                    "--template",
                    str(root / TEMPLATE_REL),
                ],
                root,
                check=False,
            )
            print(r.stdout.strip() or "(无输出)")
            if r.returncode != 0:
                print("!! 数据库回填失败（git 已推送成功，仅 DB 未更新）")
                if r.stderr.strip():
                    print(r.stderr.strip())
                sys.exit(1)

    print("\n完成。")
    print("提醒：远程模式由客户端在启动 MCP 时拉取 main，需重启会话（或重连 MCP）才生效。")


if __name__ == "__main__":
    main()
