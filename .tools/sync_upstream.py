#!/usr/bin/env python3
"""第三方 skill 上游跟进：按 .upstream.json 把登记的 skill 同步到上游版本。

纯镜像策略：上游内容整体覆盖本地副本，不做三路合并。本地要定制就别登记在这里，
改为自建 skill —— 否则下次跟进会被覆盖。

用法:
  python sync_upstream.py --check                    # 只报有没有新版，不下载
  python sync_upstream.py --apply                    # 拉新版覆盖并更新登记表
  python sync_upstream.py --apply --dry-run          # 下载并列出文件差异，不落地
  python sync_upstream.py --apply --version 7.1.0    # 跟指定版本，不跟 latest
  python sync_upstream.py --apply --only reverse-engineer-anything
  python sync_upstream.py --apply --force            # 目标有未提交改动也强行覆盖

覆盖前会检查目标目录在 git 里是否干净；有未提交改动默认拒绝执行（防止吞掉你的修改）。
覆盖后 git diff 可查全部改动，git checkout -- <dir> 可回滚。
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
SKILLS_DIR = REPO_ROOT / "skills"
REGISTRY = REPO_ROOT / ".upstream.json"
MCP_JSON = Path.home() / ".workbuddy" / "mcp.json"

IGNORE_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db"}


def fail(msg: str, code: int = 1):
    print(f"!! {msg}")
    sys.exit(code)


def run(cmd, cwd, check=True):
    r = subprocess.run(
        [str(c) for c in cmd],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and r.returncode != 0:
        fail(f"命令失败 (exit={r.returncode}): {' '.join(str(c) for c in cmd)}\n"
             f"--- stdout ---\n{r.stdout.strip()}\n--- stderr ---\n{r.stderr.strip()}")
    return r


def which(cmd: str) -> str:
    p = shutil.which(cmd)
    if not p:
        fail(f"环境里找不到命令 {cmd}，请先安装或加入 PATH")
    return p


# ---------- 上游探测 ----------

def npm_version(pkg: str, version: str | None) -> str:
    """取要跟的版本：显式指定优先，否则查 latest。"""
    if version:
        return version
    r = run([which("npm"), "view", pkg, "version"], cwd=REPO_ROOT)
    v = r.stdout.strip()
    if not v:
        fail(f"npm view {pkg} version 没有返回版本号")
    return v


def git_ref_commit(repo: str, ref: str) -> str | None:
    r = run(["git", "ls-remote", repo, f"refs/heads/{ref}"], cwd=REPO_ROOT, check=False)
    line = r.stdout.strip().splitlines()
    if not line:
        return None
    return line[0].split()[0]


def locked_mcp_version(pkg: str) -> str | None:
    """从 mcp.json 的启动参数里找出同一个包被锁定的版本，如 rea-agents@7.0.0。"""
    if not MCP_JSON.exists():
        return None
    try:
        cfg = json.loads(MCP_JSON.read_text(encoding="utf-8"))
    except Exception:
        return None
    for server in (cfg.get("mcpServers") or {}).values():
        for arg in server.get("args") or []:
            if isinstance(arg, str) and arg.startswith(pkg + "@"):
                tail = arg[len(pkg) + 1:]
                ver = tail.split("@")[0] if "@" in tail else tail
                if ver[:1].isdigit():
                    return ver
    return None


# ---------- 下载到临时目录 ----------

def fetch_npm(pkg: str, version: str, subpath: str, workdir: Path) -> Path:
    pack_dir = workdir / "pack"
    pack_dir.mkdir(parents=True, exist_ok=True)
    run([which("npm"), "pack", f"{pkg}@{version}", "--pack-destination", str(pack_dir)], cwd=REPO_ROOT)
    tgz = sorted(pack_dir.glob("*.tgz"))
    if not tgz:
        fail(f"npm pack 没有产出 .tgz：{pkg}@{version}")
    extract = workdir / "extract"
    extract.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tgz[-1]) as tf:
        try:
            tf.extractall(extract, filter="data")
        except TypeError:
            tf.extractall(extract)
    src = extract / "package" / subpath
    if not src.is_dir():
        fail(f"包内找不到目录 package/{subpath}（{pkg}@{version}）")
    return src


def fetch_git(repo: str, ref: str, subpath: str, workdir: Path) -> Path:
    clone_dir = workdir / "clone"
    run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse",
         "--branch", ref, repo, clone_dir], cwd=workdir)
    run(["git", "-C", clone_dir, "sparse-checkout", "set", subpath], cwd=workdir)
    src = clone_dir / subpath
    if not src.is_dir():
        fail(f"上游仓库里找不到目录 {subpath}（{repo}@{ref}）")
    return src


# ---------- 差异与覆盖 ----------

def rel_files(root: Path) -> dict[str, str]:
    """返回 {相对路径: 内容 md5}，忽略缓存文件。"""
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part in IGNORE_NAMES for part in p.parts) or p.suffix == ".pyc":
            continue
        out[p.relative_to(root).as_posix()] = hashlib.md5(p.read_bytes()).hexdigest()
    return out


def diff_trees(src: Path, dst: Path):
    a, b = rel_files(src), rel_files(dst)
    added = sorted(a.keys() - b.keys())
    removed = sorted(b.keys() - a.keys())
    changed = sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
    return added, changed, removed


def git_is_dirty(rel_dir: str) -> bool:
    r = run(["git", "status", "--porcelain", "--", rel_dir], cwd=REPO_ROOT, check=False)
    return bool(r.stdout.strip())


def replace_tree(src: Path, dst: Path):
    """整体替换。git 本身就是备份：git diff 可查、git checkout 可回滚。"""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


# ---------- 主流程 ----------

def main():
    ap = argparse.ArgumentParser(description="第三方 skill 上游跟进（纯镜像覆盖）")
    ap.add_argument("--check", action="store_true", help="只看有没有新版，不下载不落地")
    ap.add_argument("--apply", action="store_true", help="拉新版覆盖并更新登记表")
    ap.add_argument("--dry-run", action="store_true", help="下载并列出文件差异，不落地")
    ap.add_argument("--version", help="跟指定版本，覆盖 npm latest")
    ap.add_argument("--only", help="只处理指定的 skill 目录名")
    ap.add_argument("--force", action="store_true", help="目标有未提交改动也强行覆盖")
    ap.add_argument("--registry", default=str(REGISTRY), help="登记表路径")
    args = ap.parse_args()

    if not args.check and not args.apply:
        ap.print_help()
        fail("必须指定 --check 或 --apply", 2)

    reg_path = Path(args.registry)
    if not reg_path.exists():
        fail(f"找不到登记表 {reg_path}")

    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    skills = reg.get("skills") or {}
    if not skills:
        fail("登记表里没有任何 skill")

    if args.only:
        if args.only not in skills:
            fail(f"登记表里没有 {args.only}；现有：{', '.join(skills)}")
        skills = {args.only: skills[args.only]}

    changed_any = False
    errors = 0

    for name, meta in skills.items():
        kind = meta.get("kind")
        target = SKILLS_DIR / name
        print(f"\n=== {name} ({kind}) ===")

        try:
            if kind == "npm":
                pkg = meta.get("package")
                subpath = meta.get("subpath") or name
                if not pkg:
                    fail(f"{name}: npm 类型缺少 package 字段")
                want = npm_version(pkg, args.version)
                have = meta.get("synced_version")
                locked = locked_mcp_version(pkg)
                print(f"  上游 {pkg}@{want} / 已登记 {have or '未登记'}")
                if locked and locked != want:
                    print(f"  [注意] mcp.json 里 {pkg} 锁在 {locked}，跟到 {want} 会让 skill 描述超出"
                          f"实际 server 能力。建议：--version {locked}")
                newer = want != have
            elif kind == "git":
                repo = meta.get("repo")
                ref = meta.get("ref") or "main"
                subpath = meta.get("subpath") or name
                if not repo:
                    fail(f"{name}: git 类型缺少 repo 字段")
                want = git_ref_commit(repo, ref)
                have = meta.get("synced_commit")
                if not want:
                    fail(f"{name}: 取不到 {repo} 的 {ref} 分支 HEAD")
                print(f"  上游 {repo}@{ref} {want[:12]} / 已登记 {(have or '未登记')[:12]}")
                newer = want != have
            else:
                fail(f"{name}: 未知 kind={kind}，只支持 npm / git")

            if not target.exists():
                print(f"  [缺失] 仓库里没有 {name}/ 目录，--apply 会新建")
                newer = True

            if not newer:
                print("  [最新] 无需同步")
                continue

            if args.check:
                print("  [有新版] 跑 --apply 同步")
                changed_any = True
                continue

            with tempfile.TemporaryDirectory() as td:
                wd = Path(td)
                src = (fetch_npm(pkg, want, subpath, wd) if kind == "npm"
                       else fetch_git(repo, ref, subpath, wd))

                if target.exists():
                    added, mod, removed = diff_trees(src, target)
                    print(f"  文件差异：新增 {len(added)} / 修改 {len(mod)} / 删除 {len(removed)}")
                    for tag, items in (("+", added), ("~", mod), ("-", removed)):
                        for it in items[:12]:
                            print(f"    {tag} {it}")
                        if len(items) > 12:
                            print(f"    {tag} …另有 {len(items) - 12} 项")
                else:
                    print(f"  将新建目录，共 {len(rel_files(src))} 个文件")

                if args.dry_run:
                    print("  [dry-run] 未落地")
                    changed_any = True
                    continue

                if target.exists() and not args.force and git_is_dirty(f"skills/{name}"):
                    print(f"  [跳过] {name}/ 有未提交改动。确认要丢弃请加 --force")
                    errors += 1
                    continue

                replace_tree(src, target)
                print(f"  [已覆盖] {name}/")

            if kind == "npm":
                meta["synced_version"] = want
            else:
                meta["synced_commit"] = want
            meta["last_synced"] = date.today().isoformat()
            changed_any = True

        except SystemExit:
            raise
        except Exception as e:
            print(f"  [失败] {e}")
            errors += 1

    if not args.dry_run and not args.check and changed_any:
        reg["_meta"]["updated"] = date.today().isoformat()
        reg_path.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\n登记表已更新：{reg_path}")

    if args.check:
        print("\n提示：--check 只探测版本。同步用 --apply，预览改动用 --apply --dry-run")

    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
