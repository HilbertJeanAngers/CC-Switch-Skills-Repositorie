---
name: skill-upload-to-git
description: 把 skill 库 / MCP 服务端代码复刻、同步、发布到 git 仓库，以及跟进第三方 skill 上游版本、换新电脑一键移植、把 CC Switch 的 skill 绑定成 git 仓库来源。用于用户说"同步 skill 到仓库""把 skill 上传 git""复刻 skill 库""更新 skill 仓库""改完 MCP 推送到 git""发布 MCP""MCP 改完推上去""修改 MCP 后同步 git""第三方 skill 跟上游更新""把别人的 skill 放进来""换电脑移植 skill""迁移 skill 库""CC 里 skill 显示本地怎么办"等场景。默认源为 CC Switch 的 skill 库，默认目标为 D:\My_Program\Ai Work_Space\My Skills。
---

# Skill / MCP 上传 Git 仓库

以 git 目标库为唯一编辑起点和真相源：所有 skill / MCP 的修改都直接改 `D:/My_Program/Ai Work_Space/My Skills/`，提交推送到 git 后，由 **CC Switch 自己从仓库拉更新**（2026-12-09 起，11 个 skill 已全部绑定到 `HilbertJeanAngers/CC-Switch-Skills-Repositorie`）。核心是**git 为真相源 → 推送验证指针 → CC 里点「检查更新 / 更新」→ 用户勾选投影**。

原来那个把 skill 文件写进 CC 源库的批量脚本 `sync_skills.py` **已于 2026-12-09 删除**。CC 现在自己管主副本并按哈希校验，脚本覆盖会被判成"本地被篡改"，让「检查更新」不可信。应急时直接手工复制目录，或把仓库去掉再重新添加一次。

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
| 仓库级维护工具 | `<git 目标库>/.tools/`（不进 skill 目录，见下） |
| MCP 代码真相源 | `<git 目标库>/.mcp-servers/` |
| MCP 本地运行位置 | `C:/Users/123456/.mcp-servers/`（自写 MCP 已改为远程执行，此目录为空，**不要在此改文件**） |
| 目标 git 仓库 | 读目标文件夹的 `git remote -v`（当前 `HilbertJeanAngers/CC-Switch-Skills-Repositorie`） |

用户可覆盖源/目标。CC Switch 登记的 skill 仓库列表在 `C:/Users/123456/.cc-switch/cc-switch.db` 的 `skill_repos` 表（含 owner/name/branch/host）。

**skill 的分发只走 CC Switch**：脚本里不再有"把文件复制到 CC 源库"这个动作。CC 按内容哈希判断主副本是否被外部改动，任何绕过它的写入都会污染这个判断。

### 目录划分原则（重要）

skill 目录里放什么，取决于文件服务谁：

| 文件 | 服务对象 | 放哪 |
|---|---|---|
| `SKILL.md`、`references/`、`assets/` | agent 的说明书 | **skill 目录内**，跟着投影走 |
| 任务运行时脚本（如 `windows-disk-cleanup/scripts/scan_disk.ps1`） | 目标机器的数据 | **skill 目录内**，投影后直接可跑 |
| 仓库维护工具（发布、同步、上游跟进） | **git 仓库本身** | **仓库根 `.tools/`**，不进 skill |

仓库维护工具依赖 `.git`、`.upstream.json`、`.mcp-servers/` 这些**仓库根兄弟文件**，而它们不属于任何 skill，永远不会被投影。所以这类脚本放进 skill 目录只有一个结果：投影到 agent 后缺依赖、跑不了，还会把自己的位置误当成仓库根。此前 4 个脚本就是这样放错的，2026-12-09 已移到 `.tools/`。

### 脚本分工（都在 `<git 目标库>/.tools/`）

| 脚本 | 作用 | 能否在无仓库的机器上跑 |
|---|---|---|
| `sync_upstream.py` | **第三方 skill 一条龙**（检查→覆盖→对齐 MCP 版本→commit→push→回填） | ❌ 只能在维护机 |
| `publish.py` | **统一发布器**：任意改动 commit + push + 校验远端 + 模板变动回填（拦截 secrets） | ❌ 只能在维护机 |
| `sync_mcp_template.py` | MCP 配置模板 ↔ `cc-switch.db` 双向 | ✅ 模板可传 URL |
| `install.py` | 环境检查 + 外部 MCP 运行时检查/安装 + MCP 回填（`--bootstrap-mcp` 可 INSERT，`--env-file` 读变量文件）+ skill 安置状态 | ✅ 自动切远端模板 |

前两个脚本操作的是仓库本身（commit / push / 改工作区文件），**必须在维护机执行**。后两个只读模板、只写本机 `cc-switch.db`，所以能在任意机器上跑——`install.py` 会自动判断：仓库根有 `.git` 就用本地模板，否则从 `main` 的 raw URL 取。

## 两类机器：维护机 / 其他机器

只需要记住一条分界线——**动作分两类，不是所有脚本都要在每台机器上跑**：

| | 维护机（只有这一台） | 其他机器（任意台） |
|---|---|---|
| 有没有仓库 | 有，`D:/My_Program/Ai Work_Space/My Skills/` | **没有，不 clone** |
| 改 skill / MCP | 在这里改，commit + push | 永远不改 |
| 装 skill | — | CC Switch 绑仓库，从仓库安装 |
| 装 MCP 配置 | 改完跑 `publish.py`（提交+push+校验+回填） | 一条 `uv run <raw URL> --bootstrap-mcp` 命令 |

**其他机器上不存在"同步仓库"这个动作**：skill 由 CC 从仓库拉，MCP 代码由客户端从 raw URL 拉，脚本从 raw URL 现跑。本机不需要任何仓库文件。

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
python "D:/My_Program/Ai Work_Space/My Skills/.tools/publish.py" -m "<改了什么>"
```

`publish.py` 会依次完成五件事：

1. 收集工作区改动（`skills/`、`.mcp-servers/`、`.upstream.json`、文档都算），按类别分组展示
2. **拦截疑似密钥文件**：`secrets.env` / `*.pem` / `*.key` 等名字命中就拒绝提交（`*.example.*` 放行）
3. `git add -A` + commit + push（`-m` 省略时自动生成 message）
4. `git ls-remote` 校验**远端 HEAD == 本地 HEAD**（证明远端真指向这个提交，不只是 push 没报错）
5. 若改动含 `mcp.template.json`，自动调 `sync_mcp_template.py apply` 回填 `cc-switch.db`

参数：`--dry-run` 只看会提交什么；`--no-db` 只推 git 不回填数据库；`--no-push` 只 commit；`--paths <路径…>` 只发布指定范围；`--sync-enabled` 回填时用模板开关覆盖本机开关（默认保留本机开关）。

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

## 第三方 skill：一条龙跟上游

仓库里有两类 skill，处理方式相反：

| 类型 | 位置 | 谁改 | 上游更新时 |
|---|---|---|---|
| 自建 | 直接放在仓库根 | 你/AI 直接改 | 无上游 |
| 第三方 | 同样放根，但登记进 `.upstream.json` | **不要手改** | 整体覆盖 |

`.upstream.json` 是唯一的登记表，既是上游来源，也声明配套 MCP 的版本关系。一条记录长这样：

```json
"reverse-engineer-anything": {
  "kind": "npm",
  "package": "rea-agents",
  "subpath": "skills/reverse-engineer-anything",
  "synced_version": "7.1.0",
  "repo": "https://github.com/morluto/rea",
  "mcp_binding": { "mcp_id": "rea", "version_policy": "lock" }
}
```

- `kind`：`npm`（跟包版本，`synced_version` 记版本号）或 `git`（跟分支，`synced_commit` 记 sha，`ref` 默认 `main`）
- `mcp_binding`：声明 skill 与配套 MCP 的版本关系，一条龙靠它决定要不要动模板
  - `version_policy: lock`：skill 与 MCP server 同版本发布，更新时**自动把 `mcp.template.json` 里 `mcp_id` 的 `<package>@版本` 同步到新版本**（rea）
  - `version_policy: none`：两者独立，skill 跟上游、MCP 二进制另管，模板不动（cua）
  - 不填：纯 skill，无配套 MCP

### 一条命令走完全流程

```bash
cd "D:/My_Program/Ai Work_Space/My Skills"
python .tools/sync_upstream.py            # 一条龙（push 前确认）
```

触发后依次完成：探测上游 → 覆盖 skill 目录 → 按 `mcp_binding` 对齐模板版本 → 更新登记表 → 精准 commit + push + 校验远端 HEAD → 回填 `cc-switch.db` → 打印待办（CC 点更新、重启会话）。

四个行为细节：

- **skill 与模板是两个独立触发条件**。skill 版本落后 → 覆盖目录；模板版本漂移（skill 已最新但 `mcp.template.json` 里的 `<package>@版本` 对不上）→ 只改模板、不重复下载。所以"上次同步了 skill 却忘改模板"能被自动补上。
- **回填只限本次动过的 MCP**（内部传 `--only <id>`），不会全量覆盖数据库里其他 MCP 的本地手工配置。
- **非交互环境（Agent / CI）自动跳过 push 前确认**，等价 `--yes`；要停在 commit 前用 `--no-push`。
- **单个 skill 探测失败不阻塞其他**（如 GitHub 临时不可达），只记一条错误，最后退出码为 1。

常用开关：

| 命令 | 用途 |
|---|---|
| `--check` | 只报有没有新版，不下载不落地 |
| `--dry-run` | 下载并列文件差异 + 模板联动预览，不落地不推送 |
| `--only <name>` | 只处理一个 skill |
| `--yes` / `-y` | 跳过 push 前确认（全自动） |
| `--no-push` | 落地+commit+回填，但不 push |
| `--force` | 目标目录有未提交改动也强行覆盖 |
| `--version X` | 指定 npm 版本，覆盖 latest |

覆盖前会检查目标目录在 git 里是否干净，有未提交改动默认拒绝（防止吞掉你的修改）。回滚靠 git：`git diff` 看、`git checkout -- <目录>` 还原。

### 纯镜像，不做合并

上游内容整体覆盖本地副本。**想定制就别登记在这里**，另存为自建 skill——否则下次跟进会被覆盖。

### 收录一个新的第三方 skill

1. 从上游取出 skill 目录，原样放到 `skills/` 下（目录名和 skill 名一致）
2. 在 `.upstream.json` 的 `skills` 下加一条记录：`kind` / 来源 / `subpath` / 当前版本；有配套 MCP 就按上面的写法补 `mcp_binding`
3. 跑 `sync_upstream.py --check` 确认版本对得上、差异为零
4. 跑 `sync_upstream.py` 一条龙完成首次同步与发布

## 其他机器：不 clone 仓库也能用

**目标机器上什么都不用下载**。装好 CC Switch 后：

1. **装 skill**：CC Switch → 添加仓库 `HilbertJeanAngers/CC-Switch-Skills-Repositorie`（分支 `main`，**Subdirectory 填 `skills`**）→ 从仓库逐个安装并勾选 agent。skill 从此可「检查更新」。
   > skill 已统一放在仓库的 `skills/` 子目录下（见仓库 README §10.3）。**Subdirectory 必须填 `skills`**，留空会扫不到 skill。若某台机器是迁移前用"路径留空"绑的，需删仓库重加并填 `skills`，再重勾 agent 开关。
2. **回填 MCP 配置**（唯一需要跑命令的一步）：

```bash
uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py --bootstrap-mcp
```

新机**必须带 `--bootstrap-mcp`**：默认脚本只 UPDATE 已存在的 MCP，数据库空的时候不会建任何条目（会提示"需先在 CC Switch 添加"）；带了这个开关才会按模板把缺失的 MCP 直接 INSERT，省掉手加 9 个同名 MCP。已存在的条目仍只更新，不改你现有的开关。

先加 `--dry-run` 可以只看不写。脚本检测到本机没有 `.git`，会自动把模板来源切到远端 raw URL，然后做三件事：报缺哪些环境变量、把模板写进本机 `cc-switch.db`、检查外部 MCP 运行时（`rea`/mysql 查 `npx`/`uvx`、context7 查 key、cua-driver 查原生二进制）。

**cua-driver 本体**：上面这步只检查、不装本体。要装加 `--install-external`（按 OS 跑官方安装器，Windows→install.ps1 / Mac-Linux→install.sh），装到 `~/.workbuddy-mcps/`（无仓库机）或仓库旁（维护机），都不进 git。已装会幂等跳过。或用 `--external-only` 只看检查报告。

脚本是**单文件自包含**的（回填逻辑内联，不再下载第二个脚本）。这一点是刻意的：链式下载经过代理/缓存时可能拿到旧版本，而"其他机器"恰恰最容易中招——本机实测代理返回过 8823 字节的旧文件。

`--system-certs` 是必须的：本机证书链里有中间证书，uv 自带的 rustls 不认，不加会报 `invalid peer certificate: UnknownIssuer`。没有 uv 的话用 curl 等价写法：

```bash
curl -sL https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py -o /tmp/install.py && python /tmp/install.py --bootstrap-mcp
```

3. **设环境变量**：脚本会列出缺哪些（`NOTION_TOKEN`、`CONTEXT7_API_KEY`、`MYSQL_*`），设完再跑一次让它写进数据库。
4. **重启会话**：MCP 只在启动时拉取，不热替换运行中的进程。

前提：先打开一次 CC Switch 让它生成 `cc-switch.db`，否则脚本会提示"数据库不存在"。

## 维护机：自己这台有仓库

已推送的仓库就是全部资产：skill 目录、`.tools/`（维护脚本）、`.mcp-servers/mcp.template.json`、`.upstream.json`。MCP 代码不用搬——客户端从 `main` 的 raw URL 自拉。

```bash
git clone https://github.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie.git "D:/My_Program/Ai Work_Space/My Skills"
```

然后在 CC Switch 里「添加仓库」指向本仓库（分支 `main`、**Subdirectory 填 `skills`**），从仓库逐个安装并勾选 agent。这样 Source 列从一开始就是仓库，后续「检查更新」才可用。

接着回填 MCP 配置（本地模板优先，不联网）：

```bash
cd "D:/My_Program/Ai Work_Space/My Skills"
python .tools/install.py --dry-run    # 先看会做什么
python .tools/install.py              # 执行
```

`install.py` 依次做四件事：

1. 环境检查（`cc-switch.db` 是否就位、模板 `required_env` 里缺哪些变量）
2. 外部 MCP 运行时检查（`rea`/mysql 的 `npx`/`uvx`、context7 的 key、cua-driver 的原生二进制；`--skip-external` 可跳过，`--install-external` 会自动装缺失的原生二进制）
3. MCP 配置回填 `cc-switch.db`（模板 → 已有条目 UPDATE；新机带 `--bootstrap-mcp` 时缺失条目 INSERT）
4. 报告 skill 安置状态：装了几个、几个是仓库来源、哪些没给 workbuddy 启用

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

git 推送成功后，**由用户在 CC Switch 界面点一次更新**：

1. CC Switch → 左侧栏 `Skills` → 顶部 `已安装`
2. 页头点 **「检查更新」**（按内容哈希比对远端，只提示有变化的）
3. 有更新就点 **「更新」**，CC 重新下载并投影到已勾选的 agent

**别手工把文件塞进 `~/.cc-switch/skills/`**：CC 按哈希判断主副本是否被外部改动，绕过它的写入会让它把文件判成"本地被篡改"，之后「检查更新」的行为就不可信了。仓库连不上时，正确做法是在 CC 里把仓库删掉重加一次。

**自写 MCP 不需要这一步**（客户端从 `main` 的 raw URL 自拉），也不要把 `.mcp-servers/*` 复制到 `~/.mcp-servers/`——那个目录已空，放进去不会被执行。

若只改了 MCP 配置（模板），还要把模板回填到 CC 数据库：见 `MCP_TEMPLATE.md`（用 `publish.py` 发布时会自动做）。

### 5. 用户在 CC Switch 勾选

更新拉下来后，CC 会投影到**之前已勾选**的 agent；要新增或取消某个 agent，在 CC 里勾/取消勾即可。这一步是用户操作，AI 不代替。

注意：从本地重装成仓库来源时，`enabled_*` 开关会**按那次安装的勾选重置**，之前开着的可能被关掉。装完顺手核一遍各 agent 的开关状态。

### 6. 报告

说清楚：改了哪些文件、提交了什么、远端指针是否一致、提醒用户去 CC 点「检查更新」。**不要**声称"已分发"——分发现在是用户在 CC 里的一次点击。

## 幂等原则

若第 2 步发现工作区干净、`ls-remote` 哈希与 HEAD 一致，且 CC 里已安装版本与仓库内容一致（`diff` 无差异），说明早已同步完成——**直接报告现状，不要做无谓的 commit / push**。

## 注意

- 中文目录名在 git 里正常，不必改成英文
- 推送属于外部动作，若用户只说"复刻/同步"而没说"上传"，做到复刻即可，推送前确认
- 目标若还不是 git 仓库，先问用户要哪个远端仓库，再 `git init` + `git remote add origin <url>`
- **删除文件后 CC 会一起清掉**（2026-12-09 实测）：CC 更新时整体替换该 skill 目录，仓库里删掉的文件在 CC 主副本和 agent 目录里也会消失，不留孤本。但更新后仍建议 `diff -rq` 复核一次，确认没漏
- **行尾差异是假警报**：仓库用 `.gitattributes` 强制 LF，CC 从 GitHub 拉到的也是 LF。若 `diff` 只报某几个 `SKILL.md` 不同、`diff --strip-trailing-cr` 后一致，就是本地编辑工具写成了 CRLF，`git add --renormalize` 或直接转 LF 即可，不需要怀疑同步断了
