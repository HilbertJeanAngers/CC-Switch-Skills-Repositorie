#!/usr/bin/env python3
"""第三方 skill 上游跟进一条龙：检查 → 覆盖 → 对齐 MCP 版本 → git push → 回填 DB。

统一入口：所有"跟上游更新"都走这一个脚本，一次跑完今天原先手工串的五步。
登记表 .upstream.json 的 mcp_binding 字段声明 skill 与 MCP 的版本关系：
  - version_policy=lock ：skill 版本 == MCP 启动命令里的包版本，更新时同步改 mcp.template.json
  - version_policy=none ：两者独立，不动模板（如 cua：skill 跟 git main，二进制走官方安装器）
  - 不填 mcp_binding    ：纯 skill，无配套 MCP

用法:
  python sync_upstream.py --check                    # 只报有没有新版，不下载
  python sync_upstream.py --dry-run                  # 预览改动，不落地
  python sync_upstream.py                            # 一条龙（push 前需确认）
  python sync_upstream.py --yes                      # 一条龙，跳过确认
  python sync_upstream.py --only cua-driver          # 只处理一个
  python sync_upstream.py --no-push                  # 落地+commit+回填，但不 push

纯镜像策略：上游内容整体覆盖本地副本，不做三路合并。本地要定制就别登记在这里，
改为自建 skill —— 否则下次跟进会被覆盖。

覆盖前会检查目标目录在 git 里是否干净；有未提交改动默认拒绝执行（防止吞掉你的修改）。
回滚靠 git：git diff 看改动，git checkout -- <dir> 还原。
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
TEMPLATE = REPO_ROOT / ".mcp-servers" / "mcp.template.json"
DB = Path.home() / ".cc-switch" / "cc-switch.db"
TEMPLATE_SYNC = SCRIPT_DIR / "sync_mcp_template.py"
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
    """取要跟的版本：显式指定优先，否则查 latest。失败抛异常，由调用方记为单条错误。"""
    if version:
        return version
    r = run([which("npm"), "view", pkg, "version"], cwd=REPO_ROOT, check=False)
    v = r.stdout.strip()
    if r.returncode != 0 or not v:
        raise RuntimeError(f"npm view {pkg} version 失败：{r.stderr.strip()[:200] or '无输出'}")
    return v


def git_ref_commit(repo: str, ref: str) -> str | None:
    r = run(["git", "ls-remote", repo, f"refs/heads/{ref}"], cwd=REPO_ROOT, check=False)
    line = r.stdout.strip().splitlines()
    if not line:
        return None
    return line[0].split()[0]


def find_pkg_arg(args, pkg: str):
    """在启动参数里找 <pkg>@<版本> 这一项，返回 (下标, 版本)；找不到返回 (None, None)。"""
    for i, arg in enumerate(args or []):
        if isinstance(arg, str) and arg.startswith(pkg + "@"):
            tail = arg[len(pkg) + 1:]
            ver = tail.split("@")[0] if "@" in tail else tail
            if ver[:1].isdigit():
                return i, ver
    return None, None


def locked_mcp_version(pkg: str) -> str | None:
    """从 mcp.json 的启动参数里找出同一个包被锁定的版本，如 rea-agents@7.0.0。"""
    if not MCP_JSON.exists():
        return None
    try:
        cfg = json.loads(MCP_JSON.read_text(encoding="utf-8"))
    except Exception:
        return None
    for server in (cfg.get("mcpServers") or {}).values():
        _, ver = find_pkg_arg(server.get("args"), pkg)
        if ver:
            return ver
    return None


# ---------- MCP 模板联动（真相源是 mcp.template.json） ----------

def load_template() -> dict | None:
    if not TEMPLATE.exists():
        return None
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))


def template_mcp_doc(tpl: dict, mcp_id: str) -> dict | None:
    """取模板里某个 MCP 的条目，兼容 config 包了一层和直接 args 两种写法。"""
    if not tpl:
        return None
    return (tpl.get("mcp_servers") or {}).get(mcp_id)


def template_locked_version(tpl: dict, mcp_id: str, pkg: str) -> str | None:
    """从模板读该 MCP 启动命令里锁定的包版本。"""
    item = template_mcp_doc(tpl, mcp_id)
    if not item:
        return None
    cfg = item.get("config") or {}
    _, ver = find_pkg_arg(cfg.get("args"), pkg)
    return ver


def set_template_locked_version(tpl: dict, mcp_id: str, pkg: str, want: str) -> bool:
    """把模板里该 MCP 的 <pkg>@<旧版本> 改成 want。返回是否发生改动。"""
    item = template_mcp_doc(tpl, mcp_id)
    if not item:
        return False
    cfg = item.get("config") or {}
    idx, old = find_pkg_arg(cfg.get("args"), pkg)
    if idx is None:
        return False
    if old == want:
        return False
    cfg["args"][idx] = f"{pkg}@{want}"
    return True


def save_template(tpl: dict):
    TEMPLATE.write_text(json.dumps(tpl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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

def git_publish(message: str, files: list[str]):
    """精准暂存本次文件 → commit → push → 校验远端 HEAD == 本地 HEAD。"""
    if not files:
        print("  [跳过发布] 没有需要提交的文件")
        return False
    run(["git", "add", "--", *files], cwd=REPO_ROOT)
    staged = run(["git", "diff", "--cached", "--name-only"], cwd=REPO_ROOT).stdout.strip()
    if not staged:
        print("  [跳过发布] 暂存区无改动")
        return False
    print("\n=== 已暂存 ===")
    print(staged)
    run(["git", "commit", "-m", message], cwd=REPO_ROOT)
    local_head = run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT).stdout.strip()
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=REPO_ROOT).stdout.strip()
    push = run(["git", "push", "origin", branch], cwd=REPO_ROOT, check=False)
    if push.returncode != 0:
        fail(f"push 失败，改动只在本地：\n{push.stderr.strip() or push.stdout.strip()}")
    ls = run(["git", "ls-remote", "origin", f"refs/heads/{branch}"], cwd=REPO_ROOT).stdout.strip()
    remote_head = ls.split()[0] if ls else ""
    if remote_head != local_head:
        fail(f"远端 HEAD 与本地不一致：远端={remote_head or '空'} 本地={local_head}")
    print(f"  远端校验: origin/{branch} == {remote_head[:7]} ✓")
    return True


def db_apply(only_ids: list[str] | None = None):
    """模板变动后回填 cc-switch.db（模板 apply，不 INSERT）。

    only_ids 限定只回填本次动过的 MCP，避免全量 apply 覆盖其他 MCP 的本地手工配置。
    """
    if not DB.exists():
        print(f"  [跳过回填] 数据库不存在：{DB}")
        return
    if not TEMPLATE_SYNC.exists():
        print(f"  [跳过回填] 找不到 {TEMPLATE_SYNC}")
        return
    cmd = [sys.executable, str(TEMPLATE_SYNC), "apply", "--template", str(TEMPLATE), "--db", str(DB)]
    if only_ids:
        cmd += ["--only", *only_ids]
    r = run(cmd, cwd=REPO_ROOT, check=False)
    print(r.stdout.strip() or "(回填无输出)")
    if r.returncode != 0:
        print(f"  [回填失败] git 已推送，仅数据库未更新：{r.stderr.strip()}")


def confirm_publish():
    """push 前确认。非交互环境（Agent/CI）自动继续，避免 input() 直接 EOF 被当成取消。"""
    if not sys.stdin.isatty():
        print("\n[非交互环境] 自动继续（等价 --yes）。要停在 commit 前请用 --no-push")
        return True
    try:
        ans = input("\n即将 commit + push 到 origin/main，并回填数据库。继续？[y/N] ").strip().lower()
    except EOFError:
        print("\n[无输入] 视为取消")
        return False
    return ans in ("y", "yes")


# ---------- 主流程 ----------

def main():
    ap = argparse.ArgumentParser(description="第三方 skill 上游跟进一条龙（纯镜像覆盖）")
    ap.add_argument("--check", action="store_true", help="只看有没有新版，不下载不落地")
    ap.add_argument("--dry-run", action="store_true", help="下载并列出文件差异，不落地不推送")
    ap.add_argument("--version", help="跟指定版本，覆盖 npm latest")
    ap.add_argument("--only", help="只处理指定的 skill 目录名")
    ap.add_argument("--force", action="store_true", help="目标有未提交改动也强行覆盖")
    ap.add_argument("--yes", "-y", action="store_true", help="跳过 push 前确认")
    ap.add_argument("--no-push", action="store_true", help="落地+commit+回填，但不 push")
    ap.add_argument("--registry", default=str(REGISTRY), help="登记表路径")
    args = ap.parse_args()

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

    tpl = load_template() if TEMPLATE.exists() else None
    template_touched = False
    touched_mcp_ids: list[str] = []
    changed_any = False
    errors = 0
    summary = []

    for name, meta in skills.items():
        kind = meta.get("kind")
        target = SKILLS_DIR / name
        binding = meta.get("mcp_binding") or {}
        policy = binding.get("version_policy")   # lock / none / 空
        mcp_id = binding.get("mcp_id")
        pkg = meta.get("package")
        print(f"\n=== {name} ({kind}) ===")

        try:
            # ---------- 1. 探测上游 ----------
            if kind == "npm":
                subpath = meta.get("subpath") or name
                if not pkg:
                    fail(f"{name}: npm 类型缺少 package 字段")
                want = npm_version(pkg, args.version)
                have = meta.get("synced_version")
                print(f"  上游 {pkg}@{want} / 已登记 {have or '未登记'}")
            elif kind == "git":
                repo = meta.get("repo")
                ref = meta.get("ref") or "main"
                subpath = meta.get("subpath") or name
                if not repo:
                    fail(f"{name}: git 类型缺少 repo 字段")
                want = git_ref_commit(repo, ref)
                have = meta.get("synced_commit")
                if not want:
                    # 单个 skill 网络失败不阻塞其他 skill，记错后继续
                    print(f"  [失败] 取不到 {repo} 的 {ref} 分支 HEAD（网络或仓库不可达）")
                    errors += 1
                    continue
                print(f"  上游 {repo}@{ref} {want[:12]} / 已登记 {(have or '未登记')[:12]}")
            else:
                fail(f"{name}: 未知 kind={kind}，只支持 npm / git")

            # ---------- 2. 两个独立触发条件：skill 是否落后 / 模板是否漂移 ----------
            skill_stale = want != have or not target.exists()
            tpl_ver = None
            tpl_drift = False
            if kind == "npm" and policy == "lock" and mcp_id and pkg:
                if tpl:
                    tpl_ver = template_locked_version(tpl, mcp_id, pkg)
                    tpl_drift = bool(tpl_ver and tpl_ver != want)
                    print(f"  [绑定] lock → 模板 {mcp_id} 锁定 {tpl_ver or '未找到'}")
                else:
                    print(f"  [绑定] lock → 但找不到 {TEMPLATE}，跳过模板对齐")
            elif policy == "none":
                print("  [绑定] none → 模板不动（skill 与 MCP 独立）")
            elif kind == "npm":
                locked = locked_mcp_version(pkg)
                if locked and locked != want:
                    print(f"  [注意] mcp.json 里 {pkg} 锁在 {locked}，建议在登记表补 mcp_binding")

            if not skill_stale and not tpl_drift:
                print("  [最新] skill 与模板均无变化")
                continue

            if args.check:
                if skill_stale:
                    print("  [有新版] 去掉 --check 执行一条龙")
                if tpl_drift:
                    print(f"  [模板漂移] {mcp_id}: {pkg}@{tpl_ver} → @{want}（一条龙会修）")
                changed_any = True
                continue

            # ---------- 3. 拉取并覆盖 skill（skill 已最新时跳过下载） ----------
            if skill_stale:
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
                        print("  [dry-run] skill 未落地")
                    else:
                        if target.exists() and not args.force and git_is_dirty(f"skills/{name}"):
                            print(f"  [跳过] {name}/ 有未提交改动。确认要丢弃请加 --force")
                            errors += 1
                            continue
                        replace_tree(src, target)
                        print(f"  [已覆盖] {name}/")
                        if kind == "npm":
                            meta["synced_version"] = want
                            summary.append(f"{pkg} {want}")
                        else:
                            meta["synced_commit"] = want
                            summary.append(f"{name} {want[:12]}")
                        meta["last_synced"] = date.today().isoformat()
                        changed_any = True

            # ---------- 4. 模板版本对齐（skill 最新但模板漂移时也修） ----------
            if tpl_drift:
                if args.dry_run:
                    print(f"  [联动] 模板 {mcp_id}: {pkg}@{tpl_ver} → @{want}（dry-run 不落地）")
                    changed_any = True
                elif set_template_locked_version(tpl, mcp_id, pkg, want):
                    template_touched = True
                    if mcp_id not in touched_mcp_ids:
                        touched_mcp_ids.append(mcp_id)
                    if not skill_stale:
                        summary.append(f"{mcp_id} 模板对齐 {want}")
                    print(f"  [联动] 模板 {mcp_id}: {pkg}@{tpl_ver} → @{want}")
                    changed_any = True

        except SystemExit:
            raise
        except Exception as e:
            print(f"  [失败] {e}")
            errors += 1

    if args.check:
        print("\n提示：--check 只探测版本。去掉 --check 执行一条龙，--dry-run 预览改动")
        sys.exit(1 if errors else 0)

    if not changed_any:
        print("\n没有需要更新的 skill。")
        sys.exit(1 if errors else 0)

    if args.dry_run:
        print("\n[dry-run] 未落地、未提交、未回填。")
        sys.exit(1 if errors else 0)

    # push 前确认（非交互环境自动继续）
    if not args.yes and not args.no_push and not confirm_publish():
        print("已取消：skill 目录已覆盖，但未 commit。回滚：git checkout -- skills/<name>")
        sys.exit(0)

    # 落盘登记表
    reg["_meta"]["updated"] = date.today().isoformat()
    reg_path.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n登记表已更新：{reg_path}")

    # 落盘模板
    if template_touched:
        save_template(tpl)
        print(f"模板已更新：{TEMPLATE}")

    # 提交 + 推送（精准暂存）
    files = [str(reg_path.relative_to(REPO_ROOT))]
    for name in skills:
        if (SKILLS_DIR / name).exists():
            files.append(f"skills/{name}")
    if template_touched:
        files.append(str(TEMPLATE.relative_to(REPO_ROOT)))
    msg = "chore(skills): 跟进上游 " + " / ".join(summary)
    if args.no_push:
        run(["git", "add", "--", *files], cwd=REPO_ROOT)
        run(["git", "commit", "-m", msg], cwd=REPO_ROOT)
        print("  [no-push] 已 commit，未 push")
    else:
        git_publish(msg, files)

    # 回填数据库：只在模板真的变了时，且只回填本次动过的 MCP
    if template_touched:
        print("\n=== 回填 cc-switch.db ===")
        db_apply(touched_mcp_ids)

    print("\n=== 完成后的动作 ===")
    print("  1. CC Switch → Skills → 已安装 → 检查更新 → 更新，并重勾 agent")
    print("  2. 重启会话 / 重连 MCP（客户端只在启动时拉 main，不热替换）")
    print("  3. cua 二进制本体若要升级：install.py --install-external（与 skill 独立）")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
