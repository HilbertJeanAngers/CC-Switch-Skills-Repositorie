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

本脚本刻意做成**单文件自包含**：回填逻辑内联在这里，不再去下载
sync_mcp_template.py。原因是链式下载过一个中间层代理/缓存就可能拿到旧版本，
而"其他机器"恰恰是最容易出这种问题的地方。

skill 不在这个脚本的职责里：CC Switch 自己从仓库拉，脚本覆盖会和它的哈希
校验冲突。MCP 代码也不用安置——客户端从 raw URL 自拉，本机不留副本。
"""

import argparse
import copy
import json
import os
import platform
import re
import shutil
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

AGENTS = [
    "claude", "codex", "gemini", "grokbuild", "opencode", "hermes", "mcode",
    "pi", "agy", "kimi", "omp", "dsh", "copilot", "workbuddy",
]
MANAGED_BY_AGENT = {"node_repl"}
PLACEHOLDER = re.compile(r"\$\{([A-Z_][A-Z0-9_]*)\}")

# 由脚本自动解析、不需要用户手工设置的变量
AUTO_RESOLVED = {"USERPROFILE", "CUA_DRIVER_EXE"}


def cua_driver_exe(repo: Path) -> str | None:
    """本机 cua-driver 可执行文件绝对路径；未安装返回 None。

    维护机装在仓库旁，普通机器装在 ~/.workbuddy-mcps/，与 native_targets() 一致。
    写进 MCP 配置后就不依赖 PATH，也不用重开终端。
    """
    exe = "cua-driver.exe" if os.name == "nt" else "cua-driver"
    for base in (Path(repo) / "cua-driver-bin",
                 Path.home() / ".workbuddy-mcps" / "cua-driver-bin"):
        cand = base / exe
        if cand.exists():
            return str(cand).replace("\\", "/")
    return None


def load_env_file(path: Path) -> dict:
    """读 --env-file：支持 {"KEY": "VALUE"} 与 KEY=VALUE 两种写法。"""
    text = path.read_text(encoding="utf-8")
    if text.lstrip().startswith("{"):
        data = json.loads(text)
        return {k: v for k, v in data.items() if isinstance(v, str) and v}
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out

# ---------------------------------------------------------------------------
# 外部维护 MCP 的运行时准备
# ---------------------------------------------------------------------------
# 这些 MCP 的代码不在本仓库（rea/mysql/context7 走 npx/uvx，context7 是 http），
# cua-driver 则是原生二进制。git 只存「声明」，运行时交给官方渠道现拉，换机跑一个
# install.py 即可全部就绪。每条记录：
#   bins       命令存在性检查（全部命中才算就绪）
#   kind       npm-runtime / uv-runtime / http / native
#   native     仅 native：安装器 URL、目标目录 env、PATH 目录
EXTERNAL_MCPS = [
    {
        "id": "rea",
        "label": "REA（npm 现拉 rea-agents）",
        "bins": ["npx", "node"],
        "kind": "npm-runtime",
    },
    {
        "id": "mysql-*",
        "label": "MySQL MCP（npx / uvx 现拉）",
        "bins": [],
        "any_bins": ["npx", "uvx"],
        "kind": "npm-uv-runtime",
    },
    {
        "id": "context7",
        "label": "Context7（http MCP，仅需 API key）",
        "bins": [],
        "kind": "http",
    },
    {
        "id": "notion-notes",
        "label": "Notion Notes（uv run raw URL）",
        "bins": ["uv"],
        "kind": "uv-runtime",
    },
    {
        "id": "cua-driver",
        "label": "Cua Driver（原生二进制）",
        "bins": [],
        "kind": "native",
        "native": {
            "probe": ["cua-driver", "--version"],
            "installers": {
                "Windows": "https://cua.ai/driver/install.ps1",
                "Darwin": "https://cua.ai/driver/install.sh",
                "Linux": "https://cua.ai/driver/install.sh",
            },
            # 目标目录相对 repo（有仓库）或 home（无仓库）
            "bin_dir_rel": "cua-driver-bin",
            "home_dir_rel": ".cua-driver",
        },
    },
]

# 官方原生安装器需要这些环境变量来指向自定义目录；设了它们安装器就不会碰默认位置。
NATIVE_INSTALL_ENV_HOME = "CUA_DRIVER_RS_HOME"
NATIVE_INSTALL_ENV_DIR = "CUA_DRIVER_RS_INSTALL_DIR"


def native_targets(repo: Path, with_repo: bool, native: dict) -> tuple[Path, Path]:
    """算出原生运行时安装目标：有仓库放仓库旁，否则放 home 下统一位置。"""
    base = repo if with_repo else Path.home() / ".workbuddy-mcps"
    bin_dir = base / native["bin_dir_rel"]
    home_dir = base / native["home_dir_rel"]
    return bin_dir, home_dir


def probe_command(cmd: list[str]) -> str | None:
    """跑一条探针命令，成功返回 stdout（strip），失败返回 None。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                           encoding="utf-8", errors="replace")
        if r.returncode == 0:
            return (r.stdout or r.stderr).strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def install_native(repo: Path, with_repo: bool, native: dict, dry: bool) -> bool:
    """下载并执行官方安装器，把原生二进制装到指定目录。返回是否成功。"""
    system = platform.system()
    url = native["installers"].get(system)
    if not url:
        bad(f"不支持的平台 {system}，请手动安装 {native['probe'][0]}")
        return False
    bin_dir, home_dir = native_targets(repo, with_repo, native)
    exe = bin_dir / ("cua-driver.exe" if system == "Windows" else "cua-driver")
    if probe_command([str(exe), "--version"]) or probe_command(native["probe"]):
        ok(f"已装：{exe}")
        return True
    if dry:
        print(f"  [dry-run] 将安装 {native['probe'][0]} 到 {bin_dir}")
        return True

    # 下载安装器到临时文件（避免 iex；直接以 -File / bash 执行脚本文件）
    suffix = ".ps1" if system == "Windows" else ".sh"
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
            tmp = Path(tf.name)
        req = urllib.request.Request(url, headers={"User-Agent": "install.py"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            tmp.write_bytes(resp.read())
    except Exception as e:
        bad(f"下载安装器失败：{e}")
        return False

    env = os.environ.copy()
    env[NATIVE_INSTALL_ENV_DIR] = str(bin_dir)
    env[NATIVE_INSTALL_ENV_HOME] = str(home_dir)
    env["CUA_DRIVER_NO_CONNECT"] = "1"   # 不自动注册到其它 agent，交给 CC Switch
    env["CUA_DRIVER_NO_TEST"] = "1"

    try:
        if system == "Windows":
            cmd = ["powershell", "-NoProfile", "-NonInteractive",
                   "-ExecutionPolicy", "Bypass", "-File", str(tmp)]
        else:
            cmd = ["bash", str(tmp)]
        print(f"  安装 {native['probe'][0]} → {bin_dir} ...")
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600,
                           encoding="utf-8", errors="replace")
        if r.returncode != 0:
            tail = (r.stderr or r.stdout or "").strip()[-600:]
            bad(f"安装器退出码 {r.returncode}：{tail}")
            return False
    except Exception as e:
        bad(f"执行安装器失败：{e}")
        return False
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass

    ver = probe_command([str(exe), "--version"])
    if ver:
        ok(f"{native['probe'][0]} 安装完成：{ver.splitlines()[0]}")
        return True
    warn("安装器已执行，但无法验证二进制版本，请检查 PATH / 重启终端")
    return True


def prepare_external_mcps(repo: Path, with_repo: bool, dry: bool,
                          do_install: bool = False, only: set | None = None) -> int:
    """检查外部 MCP 运行时；install_native=True 时才真正下载安装原生二进制。
    返回有问题（缺运行时且未安装）的条目数。"""
    problems = 0
    for item in EXTERNAL_MCPS:
        if only and item["id"] not in only:
            continue
        label = item["label"]
        print(f"\n  - {label}")
        if item["kind"] == "native":
            native = item["native"]
            # 先查目标目录里的 exe（当前 shell 的 PATH 是启动快照，可能不含刚装的条目），
            # 再退回 PATH（兼容装到官方默认位置的旧实例）
            bin_dir, _ = native_targets(repo, with_repo, native)
            exe_name = "cua-driver.exe" if platform.system() == "Windows" else "cua-driver"
            candidates = [[str(bin_dir / exe_name), "--version"], native["probe"]]
            state = None
            for cand in candidates:
                state = probe_command(cand)
                if state:
                    break
            if state:
                ok(f"就绪：{state.splitlines()[0]}")
                continue
            if do_install:
                if not install_native(repo, with_repo, native, dry):
                    problems += 1
            else:
                bin_dir, _ = native_targets(repo, with_repo, native)
                warn(f"未安装原生二进制；换机请带 --install-external 安装到 {bin_dir}")
                problems += 1
            continue

        need = item.get("bins", [])
        missing = [b for b in need if not shutil.which(b)]
        if item.get("any_bins") and not any(shutil.which(b) for b in item["any_bins"]):
            missing.extend(item["any_bins"])
        if missing:
            warn(f"缺运行时 {', '.join(sorted(set(missing)))}（{item['kind']}）")
            problems += 1
        else:
            ok(f"运行时就绪（{item['kind']}）")
    return problems


def ok(msg):
    print(f"  [ok] {msg}")


def warn(msg):
    print(f"  [注意] {msg}")


def bad(msg):
    print(f"  [问题] {msg}")


def is_url(s) -> bool:
    return isinstance(s, str) and s.startswith(("http://", "https://"))


def read_text_any(src) -> str:
    """本地路径或 URL 都能读。"""
    if is_url(src):
        req = urllib.request.Request(str(src), headers={"User-Agent": "install.py"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8")
    return Path(src).read_text(encoding="utf-8")


def local_mode(repo: Path) -> bool:
    """仓库根有 .git 才算维护机；否则按"只装了 CC 的机器"处理。"""
    return (repo / ".git").exists()


def read_rows(con):
    rows = {}
    for r in con.execute("select id, name, server_config, description from mcp_servers"):
        d = dict(r)
        try:
            cfg = json.loads(d["server_config"])
        except Exception:
            cfg = {}
        on = {}
        for a in AGENTS:
            try:
                on[a] = bool(con.execute(
                    f"select enabled_{a} from mcp_servers where id=?", (d["id"],)
                ).fetchone()[0])
            except Exception:
                on[a] = False
        rows[d["id"]] = {"name": d["name"], "config": cfg, "enabled": on,
                         "description": d["description"]}
    return rows


def fill(obj, resolvers):
    """递归替换 ${VAR}；返回 (结果, 缺失变量集合)。"""
    missing = set()

    def one(s):
        def sub(m):
            key = m.group(1)
            val = resolvers.get(key)
            if val not in (None, ""):
                return str(val)
            missing.add(key)
            return m.group(0)
        return PLACEHOLDER.sub(sub, s)

    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        if isinstance(x, str):
            return one(x)
        return x

    return walk(obj), missing


def table_columns(con, table: str) -> list[str]:
    return [r[1] for r in con.execute(f"pragma table_info({table})")]


def apply_template(db_path: Path, doc: dict, dry_run: bool, bootstrap: bool = False,
                   keep_enabled: bool = True, repo: Path | None = None,
                   extra_env: dict | None = None):
    """把模板写进 cc-switch.db，返回 (rc, changed, skipped, missing_env)。

    bootstrap=True 时对数据库里不存在的 MCP 直接 INSERT 一行（用模板配置），
    省掉新机在 CC Switch 里手动添加 9 个同名 MCP 的步骤。默认 False 保持
    「只 UPDATE 不 INSERT」的原有行为。

    keep_enabled=True（默认）时，更新已有条目只改 server_config，不动各 agent 的
    启用开关——CC Switch 仍然是开关的权威；新建行时才用模板 enabled 当默认值。
    """
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    existing = read_rows(con)
    cols = table_columns(con, "mcp_servers")
    enabled_cols = [c for c in cols if c.startswith("enabled_")]
    base_cols = [c for c in ("id", "name", "server_config", "description", "homepage",
                             "docs", "tags") if c in cols]
    created = []

    resolvers = {"USERPROFILE": str(Path.home()).replace("\\", "/")}
    cua = cua_driver_exe(repo or REPO_ROOT)
    if cua:
        resolvers["CUA_DRIVER_EXE"] = cua
    extra_env = extra_env or {}
    for key in (doc.get("required_env") or {}):
        val = os.environ.get(key) or extra_env.get(key)
        if val:
            resolvers[key] = val
    # 本机数据库里已有的 token 作为后备，避免在配置好的机器上被清空
    for item in existing.values():
        text = json.dumps(item["config"], ensure_ascii=False)
        m = re.search(r"(Bearer\s+)([A-Za-z0-9._\-]{8,})", text, re.I)
        if m and "CONTEXT7_API_KEY" not in resolvers:
            resolvers["CONTEXT7_API_KEY"] = m.group(2)

    changed, skipped, missing_all = [], [], set()
    for mid, item in (doc.get("mcp_servers") or {}).items():
        if item.get("managed_by") == "agent":
            # agent 自管的 MCP（如 node_repl）：模板里的路径只是某台机器的快照，永远不写入
            skipped.append((mid, "agent 自管，模板不参与"))
            continue
        cfg, missing = fill(copy.deepcopy(item.get("config", {})), resolvers)
        missing_all |= missing
        if missing:
            skipped.append((mid, "缺变量 " + ",".join(sorted(missing))))
            continue
        if mid not in existing:
            if not bootstrap:
                skipped.append((mid, "本机 DB 无此 MCP，需先在 CC Switch 里添加（或加 --bootstrap-mcp）"))
                continue
            # bootstrap：新建一行。名字/配置来自模板，开关取模板 enabled（未列出的 agent 一律 0）
            values = {
                "id": mid,
                "name": item.get("name") or mid,
                "server_config": json.dumps(cfg, ensure_ascii=False),
                "description": item.get("description"),
                "homepage": item.get("homepage"),
                "docs": item.get("docs"),
                "tags": json.dumps(item.get("tags") or [], ensure_ascii=False),
            }
            for ec in enabled_cols:
                agent = ec[len("enabled_"):]
                values[ec] = 1 if (item.get("enabled") or {}).get(agent) else 0
            use_cols = [c for c in cols if c in values]
            ph = ",".join("?" for _ in use_cols)
            if not dry_run:
                con.execute(
                    f"insert into mcp_servers ({','.join(use_cols)}) values ({ph})",
                    [values[c] for c in use_cols],
                )
            created.append(mid)
            changed.append(mid)
            continue
        if not dry_run:
            con.execute("update mcp_servers set server_config=? where id=?",
                        (json.dumps(cfg, ensure_ascii=False), mid))
            if not keep_enabled:
                for a in AGENTS:
                    if a in (item.get("enabled") or {}):
                        con.execute(f"update mcp_servers set enabled_{a}=? where id=?",
                                    (1 if item["enabled"][a] else 0, mid))
        changed.append(mid)
    if not dry_run:
        con.commit()
    con.close()

    print("dry-run" if dry_run else "applied")
    print("  changed:", ", ".join(changed) if changed else "(none)")
    if created:
        print(f"  {'would create' if dry_run else 'created'}:", ", ".join(created))
    for mid, why in skipped:
        print("  skipped:", mid, "-", why)
    if missing_all:
        user_missing = sorted(missing_all - AUTO_RESOLVED)
        if user_missing:
            print("  需要设置的环境变量:", ", ".join(user_missing))
        if "CUA_DRIVER_EXE" in missing_all:
            print("  cua-driver 未安装：加 --install-external 自动装，装完重跑本命令即可")
    # 自动解析类变量（USERPROFILE / CUA_DRIVER_EXE）缺失不算配置错误
    return (2 if (missing_all - AUTO_RESOLVED) else 0), changed, skipped, missing_all


def repo_skills(repo: Path) -> list[str]:
    """扫描仓库里的 skill 目录（新布局在 skills/ 子目录；兼容旧的根目录布局）。"""
    skills_dir = repo / "skills"
    scan = skills_dir if skills_dir.is_dir() else repo
    if not scan.is_dir():
        return []
    return sorted(p.name for p in scan.iterdir()
                  if p.is_dir() and not p.name.startswith(".") and (p / "SKILL.md").exists())


def cc_rows(db: Path):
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
    ap.add_argument("--bootstrap-mcp", action="store_true",
                    help="对数据库里不存在的 MCP 直接 INSERT（新机免手动添加），默认只 UPDATE")
    ap.add_argument("--install-external", action="store_true",
                    help="下载安装外部原生 MCP 二进制（默认只检查不安装）")
    ap.add_argument("--skip-external", action="store_true",
                    help="跳过外部 MCP 运行时检查")
    ap.add_argument("--external-only", action="store_true",
                    help="只做外部 MCP 运行时准备，跳过数据库回填")
    ap.add_argument("--env-file", default=None,
                    help="从文件读环境变量（KEY=VALUE 或 JSON）。优先级低于真实环境变量，新机填一份即可")
    ap.add_argument("--sync-enabled", action="store_true",
                    help="用模板里的 agent 开关覆盖本机开关；默认保留本机在 CC Switch 里调的开关")
    args = ap.parse_args()

    repo = Path(args.repo)
    db = Path(args.db)
    dry = args.dry_run
    with_repo = local_mode(repo)

    extra_env = {}
    if args.env_file:
        ef = Path(os.path.expanduser(args.env_file))
        if not ef.exists():
            bad(f"--env-file 指定的文件不存在：{ef}")
            sys.exit(1)
        try:
            extra_env = load_env_file(ef)
        except Exception as e:
            bad(f"读 --env-file 失败：{e}")
            sys.exit(1)
        print(f"变量文件   : {ef}（{len(extra_env)} 项）")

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
    doc = None
    try:
        doc = json.loads(read_text_any(template))
        need = doc.get("required_env") or {}
        # 数据库里已有的 token 会被 apply 复用，不算缺失
        have_db_token = False
        if db.exists():
            try:
                con = sqlite3.connect(str(db))
                blob = " ".join((r[0] or "") for r in
                                con.execute("select server_config from mcp_servers"))
                con.close()
                have_db_token = bool(re.search(r"Bearer\s+[A-Za-z0-9._\-]{8,}", blob, re.I))
            except Exception:
                pass
        missing = [k for k in need
                   if k not in AUTO_RESOLVED
                   and not os.environ.get(k) and not extra_env.get(k)
                   and not (have_db_token and k.endswith("_API_KEY"))]
        if missing:
            warn(f"以下变量还没设置，相关 MCP 会起不来：{', '.join(missing)}")
            for k in missing:
                desc = need.get(k)
                if isinstance(desc, str):
                    print(f"        {k}: {desc}")
        else:
            ok("模板要求的变量都已设置" + ("（含变量文件）" if extra_env else ""))
        if "CUA_DRIVER_EXE" in need:
            cua = cua_driver_exe(repo)
            if cua:
                ok(f"cua-driver 已定位：{cua}")
            else:
                warn("未找到 cua-driver 二进制，该 MCP 会被跳过；需要时加 --install-external")
    except Exception as e:
        bad(f"读模板失败：{e}")
        problems += 1

    ext_problems = 0
    if not args.skip_external:
        print("\n=== 外部 MCP 运行时 ===")
        ext_problems = prepare_external_mcps(
            repo, with_repo, dry,
            do_install=args.install_external,
        )
        if args.install_external:
            print("  （已带 --install-external：缺失的原生二进制会尝试下载安装）")
        else:
            print("  （默认只检查；要自动安装缺失的原生二进制请加 --install-external）")

    rc = 0
    print("\n=== MCP 配置回填 ===")
    if args.external_only:
        print("  已按 --external-only 跳过")
    elif args.skip_mcp:
        print("  已按 --skip-mcp 跳过")
    elif not db.exists():
        print("  跳过：数据库不存在")
    elif doc is None:
        print("  跳过：模板未取到")
    else:
        rc, _, _, _ = apply_template(db, doc, dry, bootstrap=args.bootstrap_mcp,
                                     keep_enabled=not args.sync_enabled,
                                     repo=repo, extra_env=extra_env)

    print("\n=== skill 状态 ===")
    if args.external_only:
        print("  已按 --external-only 跳过")
        rows = None
    else:
        rows = cc_rows(db) if db.exists() else []
    if rows is None:
        pass
    elif not rows:
        print("  数据库里没有 skill 记录。若刚从仓库安装完，重开一次 CC Switch 再看。")
    else:
        from_repo = [n for n, _, owner in rows if owner]
        disabled = [n for n, e, _ in rows if not e]
        print(f"  已装 {len(rows)} 个，其中仓库来源 {len(from_repo)} 个（可「检查更新」）")
        if disabled:
            print(f"  没给 workbuddy 启用的：{', '.join(sorted(disabled))}")
            print("  处理：CC Switch → Skills → 已安装 → 打开 WorkBuddy 开关")

    print("\n=== 完成后的动作 ===")
    print("  1. 缺的变量：填进 secrets.env 后加 --env-file secrets.env 重跑")
    print("  2. 新机首次配置：带 --bootstrap-mcp 让缺失的 MCP 按模板自动建行")
    print("  3. 外部 MCP 二进制缺项：带 --install-external 重跑；装完重启会话")
    print("  4. 重启会话 / 重连 MCP：客户端只在启动时拉取，不热替换运行中的进程")
    print("  5. 维护机上改了东西：push 后在 CC 里点「检查更新 → 更新」")

    sys.exit(1 if (rc or problems or ext_problems) else 0)


if __name__ == "__main__":
    main()
