#!/usr/bin/env python3
"""本机安置 MCP 配置：有仓库走本地，没仓库全走远端。

两种用法：

  维护机（有 git 仓库）
    python .tools/install.py --dry-run
    python .tools/install.py

  其他机器（只有 CC Switch + 绑定仓库，不需要 clone）
    uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/\
CC-Switch-Skills-Repositorie/main/.tools/install.py

脚本会自动判断：仓库根有 .git 就用本地模板，否则从 main 的 raw URL 取。
两种情况都只做两件事：

  - 环境检查：CC 数据库在不在、模板 required_env 里缺哪些变量
  - MCP 配置回填 cc-switch.db（模板 -> 数据库，密钥从本机环境变量读）

skill 不在这个脚本的职责里：CC Switch 自己从仓库拉，脚本覆盖会和它的哈希
校验冲突。MCP 代码也不用安置——客户端从 raw URL 自拉，本机不留副本。
"""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
CC_SKILLS = Path.home() / ".cc-switch" / "skills"
CC_DB = Path.home() / ".cc-switch" / "cc-switch.db"

RAW_BASE = ("https://raw.githubusercontent.com/"
            "HilbertJeanAngers/CC-Switch-Skills-Repositorie/main")
RAW_TEMPLATE = RAW_BASE + "/.mcp-servers/mcp.template.json"
RAW_HELPER = RAW_BASE + "/.tools/sync_mcp_template.py"


def ok(msg):
    print(f"  [ok] {msg}")


def warn(msg):
    print(f"  [注意] {msg}")


def bad(msg):
    print(f"  [问题] {msg}")


def is_url(s) -> bool:
    return isinstance(s, str) and s.startswith(("http://", "https://"))


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read()


def read_text_any(src) -> str:
    if is_url(src):
        return fetch(str(src)).decode("utf-8")
    return Path(src).read_text(encoding="utf-8")


def local_mode(repo: Path) -> bool:
    """仓库根有 .git 才算维护机；否则按"只装了 CC 的机器"处理。"""
    return (repo / ".git").exists()


def helper_script() -> Path | None:
    """返回可执行的 sync_mcp_template.py 路径；远端模式下先下载到临时目录。"""
    local = SCRIPT_DIR / "sync_mcp_template.py"
    if local.exists():
        return local
    try:
        data = fetch(RAW_HELPER)
    except Exception as e:
        bad(f"下载回填脚本失败：{e}")
        return None
    tmp = Path(tempfile.gettempdir()) / "sync_mcp_template.py"
    tmp.write_bytes(data)
    return tmp


def repo_skills(repo: Path) -> list[str]:
    if not repo.is_dir():
        return []
    return sorted(p.name for p in repo.iterdir()
                  if p.is_dir() and not p.name.startswith(".")
                  and (p / "SKILL.md").exists())


def cc_rows(db: Path) -> list[tuple[str, int, str | None]]:
    """返回 [(name, enabled_workbuddy, repo_owner)]。"""
    try:
        con = sqlite3.connect(str(db))
        rows = con.execute(
            "select name, enabled_workbuddy, repo_owner from skills"
        ).fetchall()
        con.close()
        return rows
    except Exception as e:
        warn(f"读数据库失败：{e}")
        return []


def main():
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="本机安置 MCP 配置（本地/远端双模式）")
    ap.add_argument("--dry-run", action="store_true", help="只报告会做什么，不落地")
    ap.add_argument("--repo", default=str(REPO_ROOT), help="git 真相源仓库根目录")
    ap.add_argument("--db", default=str(CC_DB), help="cc-switch.db 路径")
    ap.add_argument("--template", default=None,
                    help="模板路径或 URL；默认本地有就用本地，否则用远端")
    ap.add_argument("--skip-mcp", action="store_true", help="只做检查，不写数据库")
    args = ap.parse_args()

    repo = Path(args.repo)
    db = Path(args.db)
    dry = args.dry_run
    with_repo = local_mode(repo)

    if args.template:
        template = args.template
    else:
        local_tpl = repo / ".mcp-servers" / "mcp.template.json"
        template = str(local_tpl) if local_tpl.exists() else RAW_TEMPLATE

    print(f"模式       : {'维护机（本地仓库）' if with_repo else '普通机器（远端模板）'}")
    if with_repo:
        print(f"仓库       : {repo}")
    print(f"模板来源   : {template}")
    print(f"CC 数据库  : {db}")
    print(f"执行方式   : {'dry-run（不落地）' if dry else '执行'}")

    problems = 0

    print("\n=== 环境检查 ===")
    if with_repo:
        skills = repo_skills(repo)
        if skills:
            ok(f"仓库里有 {len(skills)} 个 skill")
        else:
            warn("仓库根没找到带 SKILL.md 的目录")
    else:
        ok("本机无仓库，skill 由 CC Switch 从仓库拉取（不需要 clone）")

    if db.exists():
        ok("cc-switch.db 存在")
    else:
        bad("cc-switch.db 不存在。先打开一次 CC Switch 让它建库，再回来执行")
        problems += 1

    print("\n=== 环境变量 ===")
    try:
        tpl = json.loads(read_text_any(template))
        need = tpl.get("required_env") or {}
        missing = [k for k in need if not os.environ.get(k)]
        if missing:
            warn(f"以下变量还没设置，相关 MCP 会起不来：{', '.join(missing)}")
            for k in missing:
                desc = need.get(k)
                if isinstance(desc, str):
                    print(f"        {k}: {desc}")
        else:
            ok("模板要求的变量都已设置")
    except Exception as e:
        bad(f"读模板失败：{e}")
        problems += 1

    rc = 0
    if args.skip_mcp:
        print("\n=== MCP 配置回填 ===\n  已按 --skip-mcp 跳过")
    elif not db.exists():
        print("\n=== MCP 配置回填 ===\n  跳过：数据库不存在")
    else:
        print("\n=== MCP 配置回填 ===")
        helper = helper_script()
        if helper is None:
            rc = 1
        else:
            mcp_args = ["apply", "--db", str(db), "--template", template]
            if dry:
                mcp_args.append("--dry-run")
            r = subprocess.run([sys.executable, str(helper), *mcp_args])
            rc = r.returncode
            if rc == 0:
                ok("MCP 配置回填完成")
            else:
                bad("MCP 配置回填有问题（上方有缺变量或跳过的条目）")

    print("\n=== skill 状态 ===")
    rows = cc_rows(db) if db.exists() else []
    if not rows:
        print("  数据库里没有 skill 记录。若刚从仓库安装完，重开一次 CC Switch 再看。")
    else:
        from_repo = [n for n, _, owner in rows if owner]
        disabled = [n for n, e, _ in rows if not e]
        print(f"  已装 {len(rows)} 个，其中仓库来源 {len(from_repo)} 个"
              f"（可「检查更新」）")
        if disabled:
            print(f"  没给 workbuddy 启用的：{', '.join(sorted(disabled))}")
            print("  处理：CC Switch → Skills → 已安装 → 打开 WorkBuddy 开关")

    print("\n=== 完成后的动作 ===")
    print("  1. 设好上面列出的环境变量（缺变量的 MCP 本次不会写入）")
    print("  2. 重启会话 / 重连 MCP：客户端只在启动时拉取，不热替换运行中的进程")
    print("  3. 维护机上改了东西：push 后在 CC 里点「检查更新 → 更新」")

    sys.exit(1 if (rc or problems) else 0)


if __name__ == "__main__":
    main()
