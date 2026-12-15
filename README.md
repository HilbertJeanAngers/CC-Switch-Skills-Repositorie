# CC-Switch-Skills-Repositorie

自建的 skill 与 MCP 真相源仓库。目标是**一台机器维护，其他机器零 clone 直接使用**：
skill 由 CC Switch 从这里拉取安装，MCP 服务端代码由客户端按 raw URL 直接执行，本机不留副本。

---

## 一、这个仓库解决什么问题

- **一台机上维护**：改 skill、改 MCP 代码，只在这份仓库里改，push 之后所有机器跟上。
- **其他机器不下载仓库**：新机只需要 CC Switch + 绑定本仓库，不 clone。
- **密钥不进版本控制**：MCP 配置以脱敏模板（`${VAR}` 占位符）为准，真实密钥存在各机环境变量里。
- **第三方 skill 可跟进**：来自上游的 skill 登记在 `.upstream.json`，用脚本跟版本，不手工抄。

---

## 二、目录结构

```
.
├── .mcp-servers/               MCP 服务端代码与配置模板
│   ├── mcp.template.json       配置真相模板（密钥为 ${VAR} 占位符）
│   └── notion-notes/           notion-notes 服务端
│       ├── server.py           实际执行的代码（客户端按 raw URL 拉）
│       ├── README.md / STYLE.md / PORTABILITY.md
├── .tools/                     维护脚本，不在运行路径上
│   ├── install.py              本机安置 MCP 配置（新旧机器通用，单文件自包含）
│   ├── publish.py              统一发布：commit + push + 校验远端 + 回填 DB
│   ├── sync_mcp_template.py    模板 ↔ CC 数据库双向同步（export / apply）
│   └── sync_upstream.py        按 .upstream.json 跟进上游 skill 版本
├── .upstream.json              第三方 skill 的上游登记表
├── .gitattributes              * text=auto eol=lf，压掉 CRLF 假差异
├── .gitignore                  __pycache__ / 系统垃圾 / cua-driver 本体 / secrets.env
├── skills/                     所有 skill 统一放这里（CC Switch 的 Subdirectory）
│   └── <skill-name>/           每个目录一个 skill，必须有 SKILL.md
└── README.md
```

`skills/` 下每个带 `SKILL.md` 的子目录就是一个 skill，CC Switch 按目录名识别。

> **Subdirectory 配置**：在 CC Switch 里添加/编辑本仓库时，Owner=`HilbertJeanAngers`、Name=`CC-Switch-Skills-Repositorie`、Branch=`main`、**Subdirectory=`skills`**。仓库地址解析为 `https://github.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/tree/main/skills`。已安装的 skill 如果还指向旧路径，需要删除仓库重加并设 Subdirectory 才能继续「检查更新」（见 §10.4）。

---

## 三、新机器接入（不 clone）

前提：已安装 CC Switch，并已登录。

> **git 代理**：本机 git 全局配置固定走 `http://127.0.0.1:7890`（`~/.gitconfig` 的 `http.proxy` / `https.proxy`）。
> 新机如果代理端口不同，改成自己的端口；没有代理就先取消这两项：
> ```bash
> git config --global --unset http.proxy
> git config --global --unset https.proxy
> ```
> 脚本里的 git 子进程会自动继承全局配置，不需要单独设置。

**1. 绑定仓库**

CC Switch → 仓库管理 → 添加本仓库：

```
https://github.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie.git
```

**2. 从仓库安装 skill**

CC Switch → Skills → 从仓库安装，勾选需要的。装完 Source 应显示仓库而不是 Local。

**3. 打开对应 agent 的开关**

CC Switch → Skills → 已安装 → 打开 WorkBuddy（或其他 agent）开关。**开关关着的 skill 不会投影到该 agent，等于没装。**

**4. 准备变量文件（比逐个设系统变量省事）**

```bash
cp secrets.example.env secrets.env
# 打开 secrets.env，只填你有值的那几行，留空的会被忽略
```

`secrets.env` 已在 `.gitignore` 里，不会进 git。真实系统环境变量优先级更高，两者可混用。

**5. 安置 MCP 配置**

```bash
uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py --bootstrap-mcp --env-file secrets.env
```

新机一定要带 `--bootstrap-mcp`：默认脚本只更新已存在的 MCP，数据库空的时候什么都不会建；带了这个开关才会按模板把缺失的 MCP 直接建出来，省掉在 CC Switch 里手加的麻烦。

`--system-certs` 不能省，否则 `uv` 走系统证书链会报 `UnknownIssuer`。

脚本做两件事：环境检查（CC 数据库在不在、缺哪些变量）、把模板回填进 `cc-switch.db`。
自动判断模式：目标仓库根有 `.git` 就用本地模板，否则从 main 的 raw URL 取。

**6. 重启会话**

MCP 客户端只在启动时拉取，运行中的进程不会热替换。

> **不要为了「方便更新」在新机上 clone。** 一旦有了 `.git`，`install.py` 会切到本地模式读本地模板，
> 模板是否最新取决于你有没有 pull —— 比不 clone 更容易拿到旧配置。新机上就让它当普通机器。

---

## 四、修改流程（维护机）

维护机 = 有 clone 的仓库、跑 `python .tools/install.py` 的那台。
（下文命令统一写 `python`；若你的解释器由 uv 管理，前面加 `uv run` 即可。）

> 这一节讲每条流程**为什么**这么设计；照着敲的完整步骤在 **§十 操作手册**。
三条线彼此独立，按改的东西选一条。

### A. 改 skill

```bash
cd "D:/My_Program/Ai Work_Space/My Skills/<skill-name>"
# 编辑 SKILL.md 及其附属文件；不要改 ~/.cc-switch/skills/ 下的副本

cd "D:/My_Program/Ai Work_Space/My Skills"
git add -A && git commit -m "..." && git pull --rebase && git push
```

然后：**CC Switch → Skills → 检查更新 → 更新**，下次会话生效。

「更新」是整目录替换，会删掉仓库里已不存在的文件，也会覆盖你对投影目录的手改 —— 所以只在仓库里改。

### B. 改 MCP 代码（server.py 等）

```bash
python .tools/publish.py -m "fix: notion_search 支持分页"
```

脚本会 commit + push，并校验远端 HEAD 与本地一致（证明真的推上去了）。
若本次还动了 `mcp.template.json`，会顺带回填数据库。

之后**重启会话**即可。客户端按 raw URL 拉，没有分发、没有覆盖本地副本这两步。

注意 CDN 缓存：`raw.githubusercontent.com` 有几分钟缓存，push 完立刻重连可能还是旧版。

### C. 改 MCP 配置（模板）

```bash
# 编辑 .mcp-servers/mcp.template.json，密钥只写 ${VAR}
python .tools/install.py --dry-run    # 看会改哪几个、缺哪些变量
python .tools/install.py              # 写进 cc-switch.db
git add -A && git commit -m "..." && git push
```

模板是源，数据库是落地。**只改模板不跑 install.py，数据库里还是旧的** —— 这是最容易漏的一步。

也可以用 `python .tools/sync_mcp_template.py export` 反向从数据库导出模板（会脱敏），
再 `apply` 写回，适合先在 CC Switch 里调好再固化成模板。

---

## 五、其他机器上更新

| 改了什么 | 新机怎么做 |
|---|---|
| skill | CC Switch → 检查更新 → 更新 |
| MCP 配置 | 重跑那条 `uv run --system-certs <raw install.py>` |
| MCP 代码 | 什么都不做，重启会话 |

一句话：**改仓库 → push → skill 在 CC 点「更新」、MCP 直接重启会话。**

---

## 六、第三方 skill 跟进

`.upstream.json` 登记哪些目录来自外部、跟到哪个版本。策略是**纯镜像**：整目录覆盖，不做三路合并。

```bash
python .tools/sync_upstream.py --check                 # 只看有没有新版
python .tools/sync_upstream.py --apply --dry-run       # 列文件差异，不落地
python .tools/sync_upstream.py --apply                 # 拉新版覆盖并更新 synced_version
python .tools/sync_upstream.py --apply --version 7.1.0 # 钉版本
```

目标目录有未提交改动时默认拒绝执行，防吞掉本地修改。要定制某个上游 skill，就别登记在
`.upstream.json` 里 —— 登记了就会被覆盖，定制请另建自建 skill。

`reverse-engineer-anything` 跟的是 **npm 包版本**（`rea-agents`）而不是 git main：
skill 与 MCP server 同版本发布，跟 main 会描述出当前 server 不具备的能力。

---

## 七、约定与坑

1. **改只改仓库，不改投影。** `~/.cc-switch/skills/`、`~/.workbuddy/skills/` 都是装出来的副本，
   下次「更新」整目录替换，手改会丢。
2. **密钥永不入仓。** 模板里只有 `${VAR}`，真实值在本机环境变量或 `cc-switch.db`。
3. **多机维护先 `git pull --rebase`。** 两台机器都在写时直接 push 会被拒。
4. **`install.py` 是单文件自包含的。** 刻意不链式下载其他脚本 —— 中间层代理/缓存会给你旧版本，
   而「其他机器」正是最容易出这种问题的地方。改它的时候别拆成多文件。
5. **`skill-upload-to-git` 是维护本仓库的 skill。** 它管的是复刻、同步、发布流程本身。
6. **代理会缓存 raw 内容。** 怀疑拿到旧版时，先看脚本打印的「模板来源」，再确认是不是走了代理缓存。
7. **git 一律走本地代理 `http://127.0.0.1:7890`。** 已写入 `~/.gitconfig` 的 `http.proxy` / `https.proxy`，脚本里的 git 子进程自动继承。不要直连 GitHub，也不要用系统环境里的其他代理端口（实测 58153 对 GitHub 返回 502）。新机端口不同时改这一处即可。

---

## 八、skill 清单

| skill | 来源 | 说明 |
|---|---|---|
| `notion-course-notes` | 自建 | 整理维护 Notion 笔记：图片补注释、补齐零散知识、布局整理、体检 |
| `skill-upload-to-git` | 自建 | 维护本仓库：skill 库 / MCP 服务端代码的复刻、同步、发布 |
| `delivery-no-pseudoblock` | 自建 | 交付前 D1–D12 闸门自检，拦截伪阻断、半途交付 |
| `windows-disk-cleanup` | 自建 | Windows 磁盘只读扫描 + A/B/C 风险分级清理清单 |
| `reverse-engineer-anything` | 上游 · npm `rea-agents` | 逆向原生/托管/Electron/固件/网站，MCP 提供带证据的结果 |
| `context7-mcp` | 上游·未登记 | 拉取库的最新文档 |
| `babysit` | 上游·未登记 | 盯 PR：处理评论、解冲突、修 CI，直到可合并 |
| `loop` | 上游·未登记 | 按间隔重复执行某个 prompt 或 skill |
| `shell` | 上游·未登记 | 把 `/shell` 后面的内容当字面命令执行 |
| `split-to-prs` | 上游·未登记 | 把一堆改动拆成若干易审的小 PR |
| `create-subagent` | 上游·未登记 | 创建自定义 subagent |

> 标「上游·未登记」的是外部来源、但还没在 `.upstream.json` 里确认仓库地址与版本锚点，
> 跟进前先补登记（`kind` / `package` 或 `repo` / `synced_version` / `note`）。
> 登记不完整的，`sync_upstream.py` 无法判断版本，只能手工比对。

---

## 九、MCP 清单

配置真相在 `.mcp-servers/mcp.template.json`，下列为形态概览。

| id | 运行形态 | 说明 |
|---|---|---|
| `notion-notes` | `uv run <raw URL>` | 代码在本仓库 `.mcp-servers/notion-notes/server.py`，本机不留副本 |
| `rea` | `npx -y rea-agents@7.1.0 mcp` | npm 包，版本与 skill 同步 |
| `context7` | HTTP | `https://mcp.context7.com/mcp`，需要 `CONTEXT7_API_KEY` |
| `mysql-wttg` / `mysql-hdgt` / `mysql-zhgt` | `npx -y @pickstar-2002/mysql-mcp` | 数据库连接，变量见模板 `required_env` |
| `mcpServers-mysql` | `uvx --from mysql-mcp-server` | 与 `mysql-wttg` 同库，另一种实现 |
| `cua-driver` | `${CUA_DRIVER_EXE} mcp` | 原生二进制，apply 时解析成本机绝对路径，**不依赖 PATH** |
| `node_repl` | 本地二进制 | agent 自管（`managed_by: agent`），模板与 `install.py` 一律跳过，从不写入新机 |

---

## 十、操作手册（按场景照抄）

原理与取舍见 §三～§六，这一节只给可执行的步骤。约定：命令都在仓库根执行。

```bash
cd "D:/My_Program/Ai Work_Space/My Skills"
```

---

### 10.1 新机器 · 初始化 skill

1. 装 CC Switch，**打开一次**让它生成 `~/.cc-switch/cc-switch.db`（没有这个库后面全都没法回填）
2. CC Switch → 仓库管理 → 添加仓库：
   ```
   https://github.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie.git
   ```
   分支填 `main`，skills 路径留空
3. CC Switch → Skills → 从仓库安装，逐个勾选要的
4. 装完检查 Source 列显示的是仓库名、不是 `Local`。显示 `Local` 说明是本地导入的，永远无法「检查更新」——卸载后从仓库重装（卸载会自动备份到 `~/.cc-switch/skill-backups/`）
5. Skills → 已安装 → 打开需要的 agent 开关。**开关关着等于没装**，不会投影

> 装完顺手核一遍开关：从本地转成仓库来源重装时，`enabled_*` 会按那次安装的勾选重置。

---

### 10.2 新机器 · 初始化 MCP

**新机免手加 MCP**：默认 `install.py` 只 UPDATE（库里没有的条目会跳过、提示"需先在 CC Switch 添加"）。加 `--bootstrap-mcp` 后，缺失的 MCP 会按模板配置直接 INSERT，新机不必再一个个手动添加：

```bash
uv run --system-certs .../install.py --bootstrap-mcp --env-file secrets.env
```

`--bootstrap-mcp` 只在条目不存在时建行；已存在的仍只更新 `server_config`，**默认不动你在 CC Switch 里调的 agent 开关**（要强制对齐模板开关加 `--sync-enabled`）。缺变量的条目依然会跳过，补上变量重跑即可。

1. 准备变量：复制 `secrets.example.env` 为 `secrets.env` 并填值，之后每条命令都带 `--env-file secrets.env`。也可直接用系统环境变量（优先级更高）。`CUA_DRIVER_EXE` 由脚本自动解析，不用填
2. 要么带 `--bootstrap-mcp` 自动建，要么确认 CC Switch 里已有这些 MCP（不带该开关时只做 UPDATE）
3. 先看一遍会做什么：
   ```bash
   uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py --dry-run --env-file secrets.env
   ```
4. 确认 `skipped` 里没有"缺变量""需先添加"之后再执行：
   ```bash
   uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py --bootstrap-mcp --env-file secrets.env
   ```
5. 重启会话 / 重连 MCP。客户端只在启动时拉取，不热替换进程

**外部原生 MCP（cua-driver）**：上面第 3～4 步只会检查它的运行时、默认不装本体。要看检查报告：

```bash
uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py --external-only
```

报告里 `Cua Driver` 显示 `[注意] 未安装原生二进制` 时，带 `--install-external` 重跑，脚本会按当前 OS 下载官方安装器装本体（Windows→install.ps1，macOS/Linux→install.sh）：

```bash
uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py --install-external
```

- 装到哪：无仓库机器统一装到 `~/.workbuddy-mcps/`（`cua-driver-bin/` + `.cua-driver/`）；有仓库的维护机装到仓库旁同名目录。两条路径都不进 git
- **不依赖 PATH**：模板里 cua-driver 的 `command` 是 `${CUA_DRIVER_EXE}`，apply 时被替换成实际 exe 的绝对路径。所以不用把 `cua-driver-bin` 加进 PATH，也不用重开终端
- 二进制不入库：git 只存 skill 说明、MCP 配置与上游登记；56M 运行时交给官方渠道现拉，换机永远拿到官方最新版
- 幂等：已装会跳过；`--skip-external` 可完全跳过外部检查。rea / mysql / context7 / notion-notes 只检查 `npx`/`uv`/`uv` 等运行时，不下载
- 装完重启会话才生效（MCP 不热替换）

`--system-certs` 不能省，否则 uv 的 rustls 报 `invalid peer certificate: UnknownIssuer`。没有 uv 的话：

```bash
curl -sL https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py -o /tmp/install.py && python /tmp/install.py
```

---

### 10.3 skill 目录迁移到 `skills/` 后 · 重配 CC Switch

本仓库的 skill 曾从根目录迁到 `skills/` 子目录（为了整洁）。**迁移后必须在 CC Switch 里重配仓库的 Subdirectory**，否则「检查更新」会去仓库根找 `SKILL.md`、全部失效。

1. CC Switch → 顶部「仓库管理」→ 找到 `HilbertJeanAngers/CC-Switch-Skills-Repositorie`
2. 若不能编辑 Subdirectory，就**删除**该仓库（已装 skill 不会消失，只是暂时不能更新）
3. 重新「添加仓库」：Owner=`HilbertJeanAngers`、Name=`CC-Switch-Skills-Repositorie`、Branch=`main`、**Subdirectory=`skills`**
4. 点「刷新」重新扫描，确认 12 个 skill 全部出现且状态为「已安装」
5. 逐个点「检查更新」，确认无失效；最后再勾选一次各 agent 的启用开关（重加会按安装时的勾选重置）

> 迁移同时改了数据库里各 skill 的 `directory`（→ `skills/<name>`）和 `readme_url`，以便重加前不至于立刻断链；CC Switch 重扫后以它自己的记录为准。

---

### 10.3 维护机 · 改 skill 并发布

1. 在仓库目录里改 `SKILL.md` 或附属文件。**不要改 `~/.cc-switch/skills/` 或 `~/.workbuddy/skills/`**
2. 发布（提交 + push + 校验远端 HEAD 一条命令）：
   ```bash
   python .tools/publish.py -m "docs: <skill-name> 补 xxx 说明"
   ```
   默认只提交工作区里真实存在的改动；`secrets.env` 这类密钥文件会被拦截。多机维护时先 `git pull --rebase` 再跑
3. 去 CC Switch：Skills → 已安装 → **「检查更新」→「更新」**
4. 下次会话加载新内容

---

### 10.4 维护机 · 改自写 MCP 的代码

只改 `server.py` 里的逻辑时走这条，**不需要动模板、不需要回填数据库**。

1. 改 `.mcp-servers/notion-notes/server.py`
2. 推之前先本地验证，离线秒起（stdio 交互，看着卡住是正常的）：
   ```bash
   uv run --with "mcp>=2" --with Pillow python .mcp-servers/notion-notes/server.py
   ```
   发一次握手确认工具齐全：
   ```bash
   printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' \
     | uv run --with "mcp>=2" --with Pillow python .mcp-servers/notion-notes/server.py
   ```
3. 一键发布（commit + push + 校验远端指针 + 若改了模板则自动回填 DB）：
   ```bash
   python .tools/publish.py -m "fix: 改了什么"
   ```
4. 重启会话。客户端按 raw URL 拉 `main` 上的最新代码，本机没有副本要同步

CDN 有几分钟缓存，push 完立刻重连可能还是旧版。

---

### 10.5 维护机 · 改 MCP 配置（模板）

改了依赖、环境变量、启动参数，走这条。

1. 改 `.mcp-servers/mcp.template.json`。密钥只写 `${VAR}`，**真实值永不入仓**
2. 给本机设好新变量（`install.py` 从环境变量读值）
3. 先 dry-run：
   ```bash
   python .tools/install.py --dry-run
   ```
   `changed` 应包含目标 MCP，`skipped` 不应出现"缺变量"
4. 落地到数据库：
   ```bash
   python .tools/install.py
   ```
5. 发布：
   ```bash
   python .tools/publish.py -m "chore: 调整 xxx 配置"
   ```
6. 重启会话
7. **其他机器**要重跑一次 §10.2 的第 3～4 步才拿到新配置。代码改动不用管，配置改动必须重跑

---

### 10.6 维护机 · 新增一个自建 MCP

1. 建目录和代码：
   ```
   .mcp-servers/my-mcp/server.py
   ```
2. 本地握手验证通过（同 §10.4 第 2 步，把路径换掉）
3. 设好它需要的环境变量（缺变量的条目回填时会被跳过）
4. 模板加两条——`required_env` 加变量说明，`mcp_servers` 加条目：
   ```json
   "my-mcp": {
     "config": {
       "type": "stdio",
       "command": "uv",
       "args": ["run", "--with", "mcp>=2",
                "https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.mcp-servers/my-mcp/server.py"],
       "env": {"UV_SYSTEM_CERTS": "1", "NO_PROXY": "*", "no_proxy": "*", "MY_TOKEN": "${MY_TOKEN}"}
     },
     "enabled": {"claude": true, "workbuddy": true, "codex": false, "...": "共 14 项"},
     "description": "一句话说明",
     "managed_by": "user"
   }
   ```
   `env` 那三个是踩坑固化：证书中间链、本机代理。照抄别省
5. **先去 CC Switch 里添加一条同名 MCP**（名字必须与模板 key 完全一致）。`install.py` 只 UPDATE，库里没有就跳过（新机带 `--bootstrap-mcp` 会自动建行，不用手加）
6. 顺手在 §九 MCP 清单补一行，然后一次发布（提交 + push + 校验远端 + 回填数据库）：
   ```bash
   python .tools/publish.py -m "feat: 新增 my-mcp"
   ```
   `publish.py` 默认提交全仓库改动，所以文档可以一起发；先 push 再回填的顺序由脚本内置，不用手动控制
7. 重启会话，确认新工具出现

**其他机器**：CC 里加同名条目 → 设变量 → 重跑 §10.2 的 3～4 步。

---

### 10.7 维护机 · 第三方 skill 跟上游

前提：该 skill 已登记在 `.upstream.json`（目前只有 `reverse-engineer-anything`）。

1. 看有没有新版：
   ```bash
   python .tools/sync_upstream.py --check
   ```
2. 有新版先预览差异，不落地：
   ```bash
   python .tools/sync_upstream.py --apply --dry-run
   ```
3. 确认能接受整目录覆盖（**纯镜像，不做合并，本地定制会丢**）再执行：
   ```bash
   python .tools/sync_upstream.py --apply
   ```
   目标目录有未提交改动时默认拒绝，确认要丢再加 `--force`。只处理一个用 `--only <name>`，钉版本用 `--version x.y.z`
4. 看改了什么：
   ```bash
   git diff --stat && git status --short
   ```
5. 提交推送 + 校验远端 + CC 点更新（同 §10.3 第 3～6 步）

**未登记的上游 skill 走不通这条路**：脚本不知道仓库地址和版本锚点，只能手工比对后补登记。

---

### 10.8 维护机 · 第三方 MCP 升级（钉了版本的）

只有钉了版本的才会"不自动更新"。当前钉版本的只有 `rea`（`rea-agents@7.1.0`），它和 skill 的 `synced_version` 必须成对升——**这条联动已由 `.upstream.json` 的 `mcp_binding` 声明、`sync_upstream.py` 自动执行**，不用再手动改模板版本号：

```bash
python .tools/sync_upstream.py --dry-run   # 看要改什么
python .tools/sync_upstream.py             # 一条龙：覆盖 skill → 改模板 → 发布 → 回填
```

两步都不需要再单独跑 `install.py` 或 `publish.py`。完成后重启会话验证。

只升 skill 不升 server，skill 会描述出当前 server 根本调不到的能力。`version_policy: lock` 的条目已经把这条约束固化进流程；`version_policy: none` 的（如 cua-driver）只更新 skill 副本，不碰模板。

没钉版本的（`@pickstar-2002/mysql-mcp`、`mysql-mcp-server`）每次启动拉 latest，属于不受控自动更新。要控住就在模板里加 `@x.y.z` / `==x.y.z`。

---

### 10.9 任意机器 · 验证与排错

**skill 到底同步没有**（三处逐字节比对）：

```bash
R="D:/My_Program/Ai Work_Space/My Skills"; C=~/.cc-switch/skills; W=~/.workbuddy/skills
diff -rq -x __pycache__ "$R/skill-upload-to-git" "$C/skill-upload-to-git"
diff -rq -x __pycache__ "$C/skill-upload-to-git" "$W/skill-upload-to-git"
```

**报了差异但看着内容一样**——先查行尾，八成是 CRLF 假警报：

```bash
diff -q --strip-trailing-cr <文件A> <文件B>    # 无输出 = 内容一致，只是行尾不同
```

真差异时把工作副本转 LF（`_icon.png` 等二进制别转）：

```bash
git add --renormalize .
```

**MCP 配置有没有真进库**：

```bash
python .tools/install.py --dry-run     # 看 changed / skipped / 缺哪些变量
```

**本地和远端到底一致没**：

```bash
git rev-parse HEAD && git ls-remote origin refs/heads/main
```

**MCP 起不来**：先看是不是仓库被私有化了（`uv run <raw URL>` 会因鉴权失败直接死），再看是不是 CDN 还没刷到新版。

---

### 10.10 幂等原则

工作区干净、`ls-remote` 与 HEAD 一致、`diff -rq` 三处全绿，说明早已同步完成——**直接报告现状，不要重复 commit / push / 点更新**。`publish.py` 无改动时退出码是 `2`，不是失败。
