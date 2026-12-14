#!/usr/bin/env python3
"""仓库统一发布器：commit + push + 校验远端 + 按需回填 CC 数据库。

一个入口覆盖所有要发布的东西：
  skills/         自建 skill、跟上游后的 skill 副本
  .mcp-servers/   MCP 代码与配置模板
  .upstream.json  第三方上游登记表
  其他            README、.tools/ 脚本等

用法:
  python .tools/publish.py -m "feat: 新增 xxx skill"
  python .tools/publish.py                      # 自动生成 commit message
  python .tools/publish.py --dry-run            # 只看会提交什么
  python .tools/publish.py --no-push            # 只 commit，不推
  python .tools/publish.py --no-db              # 只推 git，不回填数据库
  python .tools/publish.py --paths skills/foo   # 只发布指定路径
  python .tools/publish.py --sync-enabled       # 回填时用模板开关覆盖本机开关

流程: 收集改动 -> 拦疑似密钥 -> 分组展示 -> add -> commit -> push -> 校验远端 HEAD
      -> 模板变动则回填 cc-switch.db -> 打印后续人工步骤

退出码: 0 成功 / 1 失败 / 2 无改动
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
DB = Path.home() / ".cc-switch" / "cc-switch.db"
TEMPLATE_REL = ".mcp-servers/mcp.template.json"
TEMPLATE_SYNC = SCRIPT_DIR / "sync_mcp_template.py"

# 疑似密钥文件：名字命中且不含 example/sample/template 的一律拒绝提交
SENSITIVE = re.compile(
    r"(^|/)(secrets?\.(json|env|ya?ml)|\.env(\..+)?|[^/]*\.(pem|key|p12|pfx))$", re.I
)
SAFE_HINT = re.compile(r"(example|sample|template)", re.I)


def run(cmd, check=True):
    r = subprocess.run(
        [str(c) for c in cmd],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and r.returncode != 0:
        print(f"!! 命令失败 (exit={r.returncode}): {' '.join(str(c) for c in cmd)}")
        if r.stdout.strip():
            print("--- stdout ---\n" + r.stdout.strip())
        if r.stderr.strip():
            print("--- stderr ---\n" + r.stderr.strip())
        sys.exit(1)
    return r


def changed_paths(only=None) -> list[str]:
    """列出工作区改动（含未跟踪文件）。only 给定时只查这些路径。"""
    cmd = ["git", "status", "--porcelain"]
    if only:
        cmd += ["--", *only]
    out = run(cmd).stdout
    paths = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        rest = line[3:].strip()
        if " -> " in rest:            # 重命名：取新路径
            rest = rest.split(" -> ", 1)[1]
        paths.append(rest.strip().strip('"'))
    return paths


def group(paths: dict[str, list[str]]):
    g = {"skills": [], "mcp": [], "registry": [], "other": []}
    for p in paths:
        n = p.replace("\\", "/")
        if n.startswith("skills/"):
            g["skills"].append(n)
        elif n.startswith(".mcp-servers/"):
            g["mcp"].append(n)
        elif n == ".upstream.json":
            g["registry"].append(n)
        else:
            g["other"].append(n)
    return g


def auto_message(g) -> str:
    parts = []
    if g["skills"]:
        names = sorted({p.split("/")[1] for p in g["skills"] if p.count("/") >= 1})
        parts.append(f"skills ({', '.join(names[:4])}" + (" 等" if len(names) > 4 else "") + ")")
    if g["mcp"]:
        parts.append("mcp")
    if g["registry"]:
        parts.append("upstream 登记表")
    if not parts:
        parts.append("docs")
    return "chore: 同步 " + " / ".join(parts)


def main():
    global REPO_ROOT
    ap = argparse.ArgumentParser(description="仓库统一发布器（commit + push + 校验 + 回填）")
    ap.add_argument("-m", "--message", default=None, help="commit message；省略则自动生成")
    ap.add_argument("--repo", default=str(REPO_ROOT), help="真相源仓库根目录")
    ap.add_argument("--paths", nargs="*", default=None, help="只发布这些路径（默认全仓库）")
    ap.add_argument("--branch", default=None, help="分支名（默认当前分支）")
    ap.add_argument("--remote", default="origin", help="远端名（默认 origin）")
    ap.add_argument("--db", default=str(DB), help="cc-switch.db 路径")
    ap.add_argument("--no-db", action="store_true", help="跳过 CC 数据库回填")
    ap.add_argument("--no-push", action="store_true", help="只 commit，不 push")
    ap.add_argument("--dry-run", action="store_true", help="只显示改动，不提交")
    ap.add_argument("--sync-enabled", action="store_true",
                    help="回填时用模板开关覆盖本机开关（默认保留本机开关）")
    args = ap.parse_args()

    root = Path(args.repo).resolve()
    if not (root / ".git").exists():
        print(f"!! 不是 git 仓库: {root}")
        sys.exit(1)
    REPO_ROOT = root

    branch = args.branch or run(["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    print(f"仓库: {root}\n分支: {branch}")

    paths = changed_paths(args.paths)
    if not paths:
        scope = "、".join(args.paths) if args.paths else "全仓库"
        print(f"\n{scope} 没有改动，无需发布。")
        sys.exit(2)

    # 密钥文件拦截：宁可停下，也不让 secrets 进版本库
    risky = [p for p in paths if SENSITIVE.search(p) and not SAFE_HINT.search(p)]
    if risky:
        print("\n!! 检测到疑似密钥文件，已拒绝提交：")
        for p in risky:
            print("   " + p)
        print("   确认要提交请把它改名或在 .gitignore 里放行；本脚本不会自动绕过。")
        sys.exit(1)

    g = group(paths)
    print("\n=== 待发布改动 ===")
    for label, key in (("skills", "skills"), ("mcp", "mcp"),
                       ("上游登记表", "registry"), ("其他", "other")):
        if g[key]:
            print(f"  [{label}] {len(g[key])} 个文件")
            for p in g[key][:10]:
                print(f"    {p}")
            if len(g[key]) > 10:
                print(f"    …另有 {len(g[key]) - 10} 个")

    template_changed = any(p.replace("\\", "/") == TEMPLATE_REL for p in paths)

    if args.dry_run:
        print("\n(dry-run，未提交任何内容)")
        return

    msg = args.message or auto_message(g)

    add_cmd = ["git", "add", "-A"]
    if args.paths:
        add_cmd += ["--", *args.paths]
    run(add_cmd)

    staged = run(["git", "diff", "--cached", "--name-only"]).stdout.strip()
    if not staged:
        print("\n暂存区无改动，结束。")
        sys.exit(2)

    run(["git", "commit", "-m", msg])
    local_head = run(["git", "rev-parse", "HEAD"]).stdout.strip()
    print(f"\n提交: {local_head[:7]}  ({msg})")

    if args.no_push:
        print("  [no-push] 未推送")
    else:
        push = run(["git", "push", args.remote, branch], check=False)
        if push.returncode != 0:
            print("!! push 失败，改动只在本地：")
            print((push.stderr or push.stdout).strip())
            sys.exit(1)
        ls = run(["git", "ls-remote", args.remote, f"refs/heads/{branch}"]).stdout.strip()
        remote_head = ls.split()[0] if ls else ""
        if remote_head != local_head:
            print(f"!! 远端 HEAD 与本地不一致：远端={remote_head or '空'} 本地={local_head}")
            sys.exit(1)
        print(f"远端校验: {args.remote}/{branch} == {remote_head[:7]} ✓")

    if template_changed and not args.no_db:
        print("\n=== mcp.template.json 有变动 → 回填 cc-switch.db ===")
        db = Path(args.db)
        if not db.exists():
            print(f"  [跳过] 数据库不存在：{db}")
        elif not TEMPLATE_SYNC.exists():
            print(f"  [跳过] 找不到 {TEMPLATE_SYNC}")
        else:
            cmd = [sys.executable, str(TEMPLATE_SYNC), "apply",
                   "--db", str(db), "--template", str(root / TEMPLATE_REL)]
            if args.sync_enabled:
                cmd.append("--sync-enabled")
            r = run(cmd, check=False)
            print(r.stdout.strip() or "(回填无输出)")
            if r.returncode != 0:
                print("!! 数据库回填失败（git 已推送成功，仅 DB 未更新）")
                print(r.stderr.strip())
                sys.exit(1)

    print("\n完成。后续人工步骤：")
    if g["skills"]:
        print("  · skill 有变动：CC Switch → Skills → 已安装 → 检查更新 → 更新，并确认 agent 开关")
    if g["mcp"]:
        print("  · MCP 有变动：重启会话 / 重连 MCP（客户端只在启动时拉 main）")
    print("  · 其他机器：MCP 配置改动需重跑 install.py 才生效；skill 由 CC 拉取")


if __name__ == "__main__":
    main()
