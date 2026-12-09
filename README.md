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
│   ├── publish_mcp.py          发布 MCP 改动：commit + push + 校验远端 + 回填 DB
│   ├── sync_mcp_template.py    模板 ↔ CC 数据库双向同步（export / apply）
│   └── sync_upstream.py        按 .upstream.json 跟进上游 skill 版本
├── .upstream.json              第三方 skill 的上游登记表
├── .gitattributes              * text=auto eol=lf，压掉 CRLF 假差异
├── .gitignore                  __pycache__ / *.pyc / .DS_Store / Thumbs.db
├── <skill-name>/               每个目录一个 skill，必须有 SKILL.md
└── README.md
```

根目录下每个带 `SKILL.md` 的子目录就是一个 skill，CC Switch 按目录名识别。

---

## 三、新机器接入（不 clone）

前提：已安装 CC Switch，并已登录。

**1. 绑定仓库**

CC Switch → 仓库管理 → 添加本仓库：

```
https://github.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie.git
```

**2. 从仓库安装 skill**

CC Switch → Skills → 从仓库安装，勾选需要的。装完 Source 应显示仓库而不是 Local。

**3. 打开对应 agent 的开关**

CC Switch → Skills → 已安装 → 打开 WorkBuddy（或其他 agent）开关。**开关关着的 skill 不会投影到该 agent，等于没装。**

**4. 设置环境变量**

模板 `required_env` 里列出的变量必须先设好，否则相关 MCP 会被跳过。启动新终端让变量生效。

**5. 安置 MCP 配置**

```bash
uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py
```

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
python .tools/publish_mcp.py -m "fix: notion_search 支持分页"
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
| `rea` | `npx -y rea-agents@7.0.0 mcp` | npm 包，版本与 skill 同步 |
| `context7` | HTTP | `https://mcp.context7.com/mcp`，需要 `CONTEXT7_API_KEY` |
| `mysql-wttg` / `mysql-hdgt` / `mysql-zhgt` | `npx -y @pickstar-2002/mysql-mcp` | 数据库连接，变量见模板 `required_env` |
| `mcpServers-mysql` | `uvx --from mysql-mcp-server` | 与 `mysql-wttg` 同库，另一种实现 |
| `node_repl` | 本地二进制 | agent 自管，`install.py` 跳过 |

---

## 十、常用命令速查

```bash
# 维护机：MCP 配置检查 / 落地
python .tools/install.py --dry-run
python .tools/install.py

# 其他机器：同样的检查 / 落地（不 clone）
uv run --system-certs https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.tools/install.py

# 发布 MCP 改动
python .tools/publish_mcp.py -m "说明改了啥"

# 模板导出 / 应用
python .tools/sync_mcp_template.py export
python .tools/sync_mcp_template.py apply

# 上游跟进
python .tools/sync_upstream.py --check
python .tools/sync_upstream.py --apply --dry-run
```
