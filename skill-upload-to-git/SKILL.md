---
name: skill-upload-to-git
description: 把 skill 库 / MCP 服务端代码复刻、同步、发布到 git 仓库，以及跟进第三方 skill 上游版本、换新电脑一键移植、把 CC Switch 的 skill 绑定成 git 仓库来源。用于用户说"同步 skill 到仓库""把 skill 上传 git""复刻 skill 库""更新 skill 仓库""改完 MCP 推送到 git""发布 MCP""MCP 改完推上去""修改 MCP 后同步 git""第三方 skill 跟上游更新""把别人的 skill 放进来""换电脑移植 skill""迁移 skill 库""CC 里 skill 显示本地怎么办"等场景。默认源为 CC Switch 的 skill 库，默认目标为 D:\My_Program\Ai Work_Space\My Skills。
---

# Skill / MCP 上传 Git 仓库

以 git 目标库为唯一编辑起点和真相源：所有 skill / MCP 的修改都直接改 `D:/My_Program/Ai Work_Space/My Skills/`，提交推送到 git 后，由 **CC Switch 自己从仓库拉更新**（2026-12-09 起，11 个 skill 已全部绑定到 `HilbertJeanAngers/CC-Switch-Skills-Repositorie`）。核心是**git 为真相源 → 推送验证指针 → CC 里点「检查更新 / 更新」→ 用户勾选投影**。

`sync_skills.py` 的常规分发职能**已退役**：CC Switch 现在自己管主副本并按哈希校验，脚本再去覆盖 `~/.cc-switch/skills/` 会被判成"本地被篡改"。它只保留两个应急用途（首次批量导入、CC 连不上仓库）。

## 三处角色（重要）

| 库 | 角色 | 谁写它 |
|---|---|---|
| **git 目标库** `D:/My_Program/Ai Work_Space/My Skills/` | **唯一编辑起点 + 真相源**，所有 skill/MCP 先在这里改 | 用户/AI 直接改 |
| **CC Switch 源库** `C:/Users/123456/.cc-switch/skills/` | 分发中枢，**由 CC Switch 从 git 仓库拉取**（绑定仓库后不再由脚本写入） | CC Switch 自动拉 |
| **各 agent 本地目录**（如 `~/.workbuddy/skills/`） | 投影产物，不直接改 | CC Switch 自动生成 |

**流程方向**：git 目标库（编辑）→ 提交推送到 git 远端 → 在 CC Switch 点「检查更新」→「更新」拉取新版 → 用户勾选投影到各 agent。**不要在 agent 本地目录或 CC 源库直接改文件**，下次更新会被覆盖。

### 判断某个 skill 是不是"真远端"

看 `cc-switch.db` 的 `skills` 表：

- `repo_owner` 为空、`id` 是 `local:<name>` → **本地导入**，CC 不知道它来自哪个仓库，无法检查更新
- `repo_owner` = `HilbertJeanAngers`、`id` 是 `HilbertJeanAngers/CC-Switch-Skills-Repositorie:<name>` → **仓库来源**，可以检查更新

CC Switch 界面里 Source 列显示 `Local` 就是前者。转换方式是**从仓库重装**，不是改数据库：UI 只认"安装"这个动作写的字段。重装前必须先卸载同名本地版，否则 CC 会静默跳过（`Skill directory '...' already exists, skipping`）。卸载会自动备份到 `~/.cc-switch/skill-backups/`。

| 角色 | 路径 |
|---|---|
| git 目标库 / 真相源 | `D:/My_Program/Ai Work_Space/My Skills/` |
| CC Switch 源库（分发目标） | `C:/Users/123456/.cc-switch/skills/` |
| MCP 代码真相源 | `<git 目标库>/.mcp-servers/` |
| MCP 本地运行位置 | `C:/Users/123456/.mcp-servers/`（自写 MCP 已改为远程执行，此目录为空，**不要在此改文件**） |
| 目标 git 仓库 | 读目标文件夹的 `git remote -v`（当前 `HilbertJeanAngers/CC-Switch-Skills-Repositorie`） |

用户可覆盖源/目标。CC Switch 登记的 skill 仓库列表在 `C:/Users/123456/.cc-switch/cc-switch.db` 的 `skill_repos` 表（含 owner/name/branch/host）。

`sync_skills.py` 一次跑两组同步：**skill 组**（源根目录 → 目标根目录）和 **mcp 组**（MCP 源 → MCP 目标）。两组用同一套「缺失复制 / 独有保留 / 同名逐文件覆盖」规则，MCP 组额外忽略 `__pycache__` 和 `*.pyc`。`--no-mcp` 可关闭 MCP 组（自写 MCP 走远程拉取，反向分发时**一律加**）。默认方向仍是 CC→git（兼容旧用法）。

**但这个脚本现在只用于应急**，常规改动不要跑它——CC 源库由 CC Switch 从仓库拉，脚本覆盖会干扰它的哈希比对。

### 脚本分工

| 脚本 | 作用 |
|---|---|
| `sync_skills.py` | **应急**：skill 组批量复制（首次导入 / CC 拉不到仓库时）。常规更新不用 |
| `publish_mcp.py` | MCP 代码一键发布到 git + 校验远端指针 |
| `sync_mcp_template.py` | MCP 配置模板 ↔ `cc-switch.db` 双向 |
| `sync_upstream.py` | 第三方 skill 跟上游版本（读 `.upstream.json`） |
| `install.py` | 换新电脑一键移植，编排上面几个并报待勾选项 |

## 改完 MCP 推到 git（一键发布）

触发场景：用户说"改完 MCP 推上去""发布 MCP""把 MCP 改动同步到 git"。

### 只管自己写的 MCP

本流程**只负责自己写的 MCP**——当前就是 `notion-notes`，代码在 `.mcp-servers/notion-notes/`。

其余用 `npx` / `uvx` 现拉别人包的 MCP（`rea`、`mysql-*`、`context7`、`node_repl`），代码在 npm 或 PyPI，不在本库，**不用管，也不要往这里挂**。

### 没有"本地同步"这一步

git 里的 `server.py` **就是正在跑的那一份**——客户端每次启动 MCP 时从 `main` 分支拉取。所以要改就直接改真相源，改完 push 就是发布，中间不存在"本地副本 → 同步到 git"的动作。

**别再去 `~/.mcp-servers/` 找文件改**：notion-notes 的本地副本已于 2026-12-08 删除，该目录为空。在那儿新建文件不会被执行，只会造成错觉。

### 一条命令发布

```bash
python "D:/My_Program/Ai Work_Space/My Skills/skill-upload-to-git/scripts/publish_mcp.py" -m "<改了什么>"
```

`publish_mcp.py` 会依次完成四件事：

1. 列出 `.mcp-servers/` 下的改动（含新增未跟踪文件）
2. `git add -A -- .mcp-servers` + commit + push
3. `git ls-remote` 校验**远端 HEAD == 本地 HEAD**（证明远端真指向这个提交，不只是 push 没报错）
4. 若改动含 `mcp.template.json`，自动调 `sync_mcp_template.py apply` 回填 `cc-switch.db`

参数：`--dry-run` 只看会提交什么；`--no-db` 只推 git 不回填数据库；`--repo` / `--branch` / `--remote` / `--db` 覆盖默认值。

退出码：`0` 成功 / `1` 失败 / `2` 无改动（幂等，无改动时不要重复提交）。

### 发布前先验证

不用等 push——直接跑真相源那个文件就能测，离线、秒起：

```bash
uv run --with "mcp>=2" --with Pillow python "D:/My_Program/Ai Work_Space/My Skills/.mcp-servers/notion-notes/server.py"
```

用 stdio 握手验证工具是否齐全（initialize → notifications/initialized → tools/list），确认改坏了就别推。

### 发布后

要**重启会话或重连 MCP** 才生效：客户端只在启动时拉 `main`，不会热替换正在跑的进程。这一步不完成，用户会以为"推了没生效"。

**注意**：远程模式依赖仓库公开。若把仓库改为私有，`uv run <raw URL>` 将因鉴权失败而无法启动 MCP——留在此模式就不要私有化。

## 第三方 skill：跟上游版本走

仓库里有两类 skill，处理方式相反：

| 类型 | 位置 | 谁改 | 上游更新时 |
|---|---|---|---|
| 自建 | 直接放在仓库根 | 你/AI 直接改 | 无上游 |
| 第三方 | 同样放根，但登记进 `.upstream.json` | **不要手改** | 整体覆盖 |

`.upstream.json` 是第三方 skill 的上游登记表，一条记录长这样：

```json
"reverse-engineer-anything": {
  "kind": "npm",
  "package": "rea-agents",
  "subpath": "skills/reverse-engineer-anything",
  "synced_version": "7.0.0",
  "repo": "https://github.com/morluto/rea"
}
```

`kind` 支持两种：

- `npm`：跟 npm 包版本，`synced_version` 记版本号
- `git`：跟仓库分支，`synced_commit` 记 commit sha，`ref` 默认 `main`

### 用法

```bash
python skill-upload-to-git/scripts/sync_upstream.py --check           # 只看有没有新版
python skill-upload-to-git/scripts/sync_upstream.py --apply --dry-run # 下载并列文件差异
python skill-upload-to-git/scripts/sync_upstream.py --apply           # 覆盖并更新登记表
```

`--apply` 覆盖前会检查目标目录在 git 里是否干净，有未提交改动默认拒绝执行（防止吞掉你的修改），确认要丢再加 `--force`。`--only <name>` 只处理一个。

### 纯镜像，不做合并

上游内容整体覆盖本地副本。**想定制就别登记在这里**，另存为自建 skill——否则下次跟进会被覆盖。回滚靠 git 本身：`git diff` 看改动，`git checkout -- <目录>` 还原。

### 版本必须和 MCP 对齐

skill 和它配套的 MCP server 是同一版本发布的。`sync_upstream.py` 会读 `~/.workbuddy/mcp.json` 里同一个包被锁定的版本，和上游 latest 不一致时给出提示——这时候用 `--version <锁定版本>` 跟着锁，否则 skill 会描述出当前 server 根本调不到的能力。

rea 就是这种：官方 SKILL.md 原话是 `a skill installed from repository main may describe capabilities absent from an older npm release`。所以它跟 npm 版本，不跟 `morluto/rea` 的 main。

### 收录一个新的第三方 skill

1. 从上游取出 skill 目录，原样放到仓库根（目录名和 skill 名一致）
2. 在 `.upstream.json` 的 `skills` 下加一条记录，字段照现有那条写
3. 跑 `sync_upstream.py --check` 确认版本对得上、差异为零
4. 走下面的正常提交流程

## 换新电脑：一键移植

已推送的仓库就是全部资产：skill 目录、`.mcp-servers/mcp.template.json`、`.upstream.json`。MCP 代码不用搬——客户端从 `main` 的 raw URL 自拉。

```bash
git clone https://github.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie.git "D:/My_Program/Ai Work_Space/My Skills"
cd "D:/My_Program/Ai Work_Space/My Skills/skill-upload-to-git/scripts"
python install.py --dry-run    # 先看会做什么
python install.py              # 执行
```

`install.py` 依次做四件事：

1. 环境检查（git 仓库、CC 目录、数据库、模板 `required_env` 里缺哪些变量）
2. 备选：skill 组复制到 CC Switch 源库（`sync_skills.py --no-mcp`，只在 CC 拉不到仓库时用；正常路径是在 CC 里加仓库后从仓库安装）
3. MCP 配置回填 `cc-switch.db`（`sync_mcp_template.py apply`）
4. 列出还需要你在 CC Switch 里勾选的 skill

**新机推荐路径**：`git clone` → 在 CC Switch 加仓库 `HilbertJeanAngers/CC-Switch-Skills-Repositorie`（分支 main、skills 路径留空）→ 从仓库逐个安装并勾选 agent → 跑 `install.py` 只做 MCP 回填与环境检查。这样 Source 列从一开始就是仓库，后续「检查更新」才可用。

### 仍需人工的三件

- **环境变量**：`NOTION_TOKEN`、`CONTEXT7_API_KEY`、`MYSQL_*` 等，按脚本列出的清单设好
- **CC Switch 勾选**：决定哪些 skill 给哪些 agent 用，这一步 AI 不代替
- **重启会话**：MCP 只在启动时拉取 `main`，不热替换正在跑的进程

### 前置条件

新机要先装好 CC Switch 并打开一次，让它生成 `cc-switch.db`（有表结构才能回填）。缺数据库时脚本会跳过 MCP 回填并提示。

## 流程（新：git 为真相源）

### 1. 在 git 目标库直接编辑

所有 skill / MCP 的修改**直接改 `D:/My_Program/Ai Work_Space/My Skills/` 里的文件**，这是唯一编辑起点。在原本基础上增量改，不推倒重来、不删目标已有文件。

### 2. 精准提交并推送

```bash
cd "D:/My_Program/Ai Work_Space/My Skills"
git add -- <只列出本次实际改动的文件/目录>   # 不用 git add -A
git diff --cached --name-only   # 确认暂存区只有本次改动
git commit -m "<描述本次改动的 message>"
git push origin main
```

**精准提交**：只暂存本次真正改过的文件，改哪个 skill 就只动哪个。

### 3. 推送验证（必做）

本地 `origin/main` 只是缓存引用，**不能只信它**。必须查远端真实指针与本地 HEAD 比对，一致才算成功：

```bash
git ls-remote origin refs/heads/main
git rev-parse HEAD
```

### 4. 在 CC Switch 里拉取新版

git 推送成功后，**由用户在 CC Switch 界面点一次更新**，不要跑 `sync_skills.py`：

1. CC Switch → 左侧栏 `Skills` → 顶部 `已安装`
2. 页头点 **「检查更新」**（按内容哈希比对远端，只提示有变化的）
3. 有更新就点 **「更新」**，CC 重新下载并投影到已勾选的 agent

**为什么不用脚本了**：CC 现在按哈希判断本地副本是否被改过。用 `sync_skills.py` 覆盖 `~/.cc-switch/skills/` 会让它把文件判成"本地被篡改"，之后「检查更新」的行为就不可信了。脚本只在两种情况下用：新机首次批量导入，或 CC 拉不到仓库时应急。

**自写 MCP 不需要这一步**（客户端从 `main` 的 raw URL 自拉），所以任何应急分发都要加 `--no-mcp`，否则 MCP 组会把 `.mcp-servers/*` 复制回 `~/.mcp-servers/`，把已删除的目录重建出来，让你以为它还在本地生效。

若只改了 MCP 配置（模板），还要把模板回填到 CC 数据库：见 `MCP_TEMPLATE.md`（用 `publish_mcp.py` 发布时会自动做）。

### 5. 用户在 CC Switch 勾选

更新拉下来后，CC 会投影到**之前已勾选**的 agent；要新增或取消某个 agent，在 CC 里勾/取消勾即可。这一步是用户操作，AI 不代替。

注意：从本地重装成仓库来源时，`enabled_*` 开关会**按那次安装的勾选重置**，之前开着的可能被关掉。装完顺手核一遍各 agent 的开关状态。

### 6. 报告

说清楚：改了哪些文件、提交了什么、远端指针是否一致、提醒用户去 CC 点「检查更新」。**不要**声称"已分发"——分发现在是用户在 CC 里的一次点击。

## 幂等原则

若第 1 步发现 git 目标库与 CC 源库一致、且 `ls-remote` 哈希与 HEAD 一致，说明早已同步完成——**直接报告现状，不要做无谓的 commit / push / 分发**。

## 注意

- 中文目录名在 git 里正常，不必改成英文
- 推送属于外部动作，若用户只说"复刻/同步"而没说"上传"，做到复刻即可，推送前确认
- 目标若还不是 git 仓库，先问用户要哪个远端仓库，再 `git init` + `git remote add origin <url>`
