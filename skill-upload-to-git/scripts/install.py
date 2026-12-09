#!/usr/bin/env python3
"""新机一键移植：把 git 真相源的 skill + MCP 配置安置到本机。

换电脑后只需要三步：
  1. git clone <仓库> 到任意位置
  2. python skill-upload-to-git/scripts/install.py --dry-run   # 先看会做什么
  3. python skill-upload-to-git/scripts/install.py             # 执行
  4. 打开 CC Switch 勾选要给哪些 agent 用（脚本会列出待勾选项）

本脚本做三件事：
  - skill 组：仓库根目录的 skill 反向分发到 CC Switch 源库（调 sync_skills.py）
  - MCP 配置：.mcp-servers/mcp.template.json 回填 cc-switch.db（调 sync_mcp_template.py）
  - 报告：列出还需要人工在 CC Switch 界面勾选的 skill

MCP 代码不需要安置：notion-notes 已改为客户端从 GitHub raw URL 拉取，
本机不保存副本，所以同步时一律加 --no-mcp，避免把空目录重建出来造成错觉。
"""

import argparse
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1]
CC_SKILLS = Path.home() / ".cc-switch" / "skills"
CC_DB = Path.home() / ".cc-switch" / "cc-switch.db"
TEMPLATE = REPO_ROOT / ".mcp-servers" / "mcp.template.json"


def ok(msg):
    print(f"  [ok] {msg}")


def warn(msg):
    print(f"  [注意] {msg}")


def bad(msg):
    print(f"  [问题] {msg}")


def call(script: Path, args: list[str], label: str) -> int:
    if not script.exists():
        bad(f"缺少脚本 {script}")
        return 1
    print(f"\n--- {label} ---")
    r = subprocess.run([sys.executable, str(script), *args])
    return r.returncode


def repo_skills() -> list[str]:
    return sorted(p.name for p in REPO_ROOT.iterdir()
                  if p.is_dir() and not p.name.startswith("."))


def pending_selection(db: Path) -> list[str]:
    """列出仓库里有、但 CC Switch 还没给 workbuddy 启用的 skill。"""
    if not db.exists():
        return []
    names = set(repo_skills())
    try:
        con = sqlite3.connect(str(db))
        rows = con.execute(
            "select name, enabled_workbuddy from skills"
        ).fetchall()
        con.close()
    except Exception as e:
        warn(f"读数据库失败，跳过勾选检查：{e}")
        return []
    return sorted(n for n, enabled in rows if n in names and not enabled)


def main():
    # 行缓冲：避免本脚本的 print 被缓存在子进程输出之后，导致日志顺序错乱
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="新机一键移植 skill + MCP 配置")
    ap.add_argument("--dry-run", action="store_true", help="只报告会做什么，不落地")
    ap.add_argument("--repo", default=str(REPO_ROOT), help="git 真相源仓库根目录")
    ap.add_argument("--cc-skills", default=str(CC_SKILLS), help="CC Switch 源库目录")
    ap.add_argument("--db", default=str(CC_DB), help="cc-switch.db 路径")
    ap.add_argument("--skip-skills", action="store_true", help="跳过 skill 分发")
    ap.add_argument("--skip-mcp", action="store_true", help="跳过 MCP 配置回填")
    args = ap.parse_args()

    repo = Path(args.repo)
    cc_skills = Path(args.cc_skills)
    db = Path(args.db)
    dry = args.dry_run

    print(f"真相源仓库 : {repo}")
    print(f"CC 源库    : {cc_skills}")
    print(f"CC 数据库  : {db}")
    print(f"模式       : {'dry-run（不落地）' if dry else '执行'}")

    problems = 0

    print("\n=== 环境检查 ===")
    if not repo.is_dir():
        bad(f"仓库目录不存在：{repo}")
        sys.exit(1)
    if not (repo / ".git").exists():
        warn(f"{repo} 不是 git 仓库，继续但无法校验版本")
    else:
        ok("git 仓库就位")
    skills = repo_skills()
    if not skills:
        bad("仓库根目录下没有 skill 目录")
        sys.exit(1)
    ok(f"发现 {len(skills)} 个 skill：{', '.join(skills)}")

    if cc_skills.exists():
        ok("CC 源库目录存在")
    else:
        if dry:
            warn(f"CC 源库目录不存在，执行时会创建：{cc_skills}")
        else:
            cc_skills.mkdir(parents=True, exist_ok=True)
            ok(f"已创建 CC 源库目录：{cc_skills}")

    if db.exists():
        ok("cc-switch.db 存在")
    else:
        warn("cc-switch.db 不存在。先打开一次 CC Switch 让它生成数据库，再执行 MCP 回填")
        problems += 1

    print("\n=== 环境变量 ===")
    if TEMPLATE.exists():
        try:
            tpl = json.loads(TEMPLATE.read_text(encoding="utf-8"))
            need = tpl.get("required_env") or {}
            missing = []
            import os
            for key in need:
                if not os.environ.get(key):
                    missing.append(key)
            if missing:
                warn(f"以下环境变量还没设置，MCP 可能起不来：{', '.join(missing)}")
                for k in missing:
                    desc = need.get(k)
                    if isinstance(desc, str):
                        print(f"        {k}: {desc}")
            else:
                ok("模板要求的变量都已设置")
        except Exception as e:
            warn(f"读模板失败：{e}")

    rc_all = 0

    if not args.skip_skills:
        skill_args = ["--source", str(repo), "--target", str(cc_skills), "--no-mcp"]
        if dry:
            skill_args.append("--dry-run")
        rc = call(SCRIPT_DIR / "sync_skills.py", skill_args, "skill 分发到 CC 源库")
        rc_all = rc_all or rc
        if rc == 0:
            ok("skill 组分发完成")
        else:
            bad("skill 组分发失败")

    if not args.skip_mcp:
        if db.exists():
            mcp_args = ["apply", "--db", str(db), "--template", str(TEMPLATE)]
            if dry:
                mcp_args.append("--dry-run")
            rc = call(SCRIPT_DIR / "sync_mcp_template.py", mcp_args, "MCP 模板回填数据库")
            rc_all = rc_all or rc
            if rc == 0:
                ok("MCP 配置回填完成")
            else:
                bad("MCP 配置回填失败")
        else:
            warn("跳过 MCP 回填：数据库不存在")

    print("\n=== 还需你在 CC Switch 里做 ===")
    todo = pending_selection(db) if not dry else []
    if dry:
        print("  dry-run 不检查勾选状态，执行后会列出。")
    elif todo:
        print("  以下 skill 还没给 workbuddy 启用，请在 CC Switch 界面勾选：")
        for n in todo:
            print(f"    - {n}")
    else:
        print("  没有待勾选项，或数据库里还没有这些记录。")
        print("  若 CC Switch 里看不到新 skill，先在它界面里刷新一次 skill 列表。")

    print("\n=== 完成后的动作 ===")
    print("  1. 在 CC Switch 勾选 skill → 它会投影到各 agent 本地目录")
    print("  2. 重启会话 / 重连 MCP：客户端只在启动时拉取，不会热替换正在跑的进程")
    print("  3. 第三方 skill 想跟上游：--dry-run 看差异后跑 sync_upstream.py --apply")

    sys.exit(1 if rc_all else 0)


if __name__ == "__main__":
    main()
