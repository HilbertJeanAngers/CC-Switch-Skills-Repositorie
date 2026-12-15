# MCP 配置移植性改造说明（2026-11-21）

## 改了什么

把 4 个 mysql MCP 从"硬编码失效路径 + 明文密钥"改造成"npx 现拉包 + 环境变量引用"，功能完全不变。

| 项目 | 改造前 | 改造后 |
|---|---|---|
| 启动命令 | `cmd /c node C:\nvm4w\nodejs\node_modules\@pickstar-2002\mysql-mcp\dist\index.js`（路径已失效→红点） | `npx -y @pickstar-2002/mysql-mcp`（运行时现拉同一个包） |
| 数据库地址/密码 | 明文写在配置里 | `${MYSQL_组_字段}` 引用，真实值在用户环境变量 |
| Python 版 mcpServers-mysql | 命令保持 uvx 不变 | 仅 env 改成变量引用 |

**没动**：context7、node_repl。

notion（官方 MCP）记录已于 09:17 从 CC Switch 删除（此前已取消分发、无人使用）；notion-notes 自身的改造见下方小节。

## 为什么这样改

- npm 包 `@pickstar-2002/mysql-mcp` 本体还在 npm 缓存里，`npx -y` 能现拉，15 个 `mysql_*` 工具完整保留——不是换成别的包。
- 包用标准 `process.env.MYSQL_*` 读配置，环境变量名与原来一致。
- Claude Code 官方支持配置里的 `${VAR}` 展开（command/args/env/headers 都行），所以外置是标准做法。

## 新设的用户环境变量（15 个）

```
MYSQL_WTTG_HOST/PORT/USER/PASSWORD/DATABASE     39.184.152.5 / 10061 / ...
MYSQL_ZHGT_HOST/PORT/USER/PASSWORD/DATABASE     183.236.130.104 / 23306 / ...
MYSQL_HDGT_HOST/PORT/USER/PASSWORD/DATABASE     59.32.228.130 / 7574 / ...
```

## 改了两处（必须一致）

1. `C:\Users\123456\.cc-switch\cc-switch.db` 的 `mcp_servers` 表（CC Switch 的源）
2. `C:\Users\123456\.claude.json` 的 `mcpServers`（Claude Code 实际读取）

## 备份位置

- 数据库：`C:\Users\123456\.cc-switch\cc-switch.db.bak-before-portability-20261121-090157`
- Claude 配置：`C:\Users\123456\.claude.json.bak-before-portability-20261121-091202`

## 生效步骤（重要）

CC Switch 当时正在运行（PID 23068，从 2026-11-20 16:21 起）。它内存里是旧配置，**若此时触发写回会覆盖本次改动**。请：

1. **完全退出 CC Switch**（托盘图标右键退出，不是关窗口）
2. 重新打开 CC Switch——它会重新读数据库，加载新配置
3. 重启 Claude Code 会话（让新环境变量生效，并重新读 `.claude.json`）

## notion 官方 MCP 记录已删除（2026-11-21 09:17）

旧的 notion 官方 MCP（`cmd /c npx -y @notionhq/notion-mcp-server`）此前已取消分发、`.claude.json` 和 `config.toml` 里也都没有它，属于无人使用的僵尸记录，已从 CC Switch 数据库删除。删除前备份：`cc-switch.db.bak-before-delete-notion-20261121-091712`。

Notion 能力由本目录的 notion-notes 独占提供（大脑）；`notion-course-notes` Skill 只做流程判断（手），不含脚本、不直连 API。

## notion-notes 自身改造（2026-11-21 09:17）

按同样的"现拉包"标准改造我自建的 notion-notes server：

| 项目 | 改造前 | 改造后 |
|---|---|---|
| 启动命令 | 硬编码 `C:/Users/123456/.workbuddy/binaries/python/versions/3.13.12/python.exe` | `uv run --with mcp>=2 --with Pillow python server.py`（uv 在 PATH，运行时自动装依赖） |
| 依赖 | 需预装 mcp + Pillow 到特定 Python | uv 自动拉取，换机不用 `pip install` |

- CC Switch 已把 notion-notes 导入数据库并分发给 WorkBuddy；改了两处保持一致：`~/.workbuddy/mcp.json` + 数据库 `mcp_servers` 表
- 备份：`.workbuddy/mcp.json.bak-before-notionnotes-uv-20261121-091739` 和 `cc-switch.db.bak-before-notionnotes-uv-20261121-091739`
- 验证通过：按新配置启动握手成功、8 工具齐全、`notion_search` 返回 2 条结果

## 换电脑时的迁移步骤

```
1. 装 Node.js（npx 需要，任意版本，加入 PATH）
2. 装 uv（notion-notes 需要：pip install uv 或官网脚本，加入 PATH）
3. 设 15 个用户环境变量（照上面清单，值见旧机环境变量）
4. 把 .claude.json 里的 mcpServers 段拷过去（已是 ${VAR} 引用，无需改路径）
5. 把 ~/.workbuddy/mcp.json 拷过去（notion-notes 用 uv 现拉，无硬编码路径）
6. 若用 CC Switch：把改好的 cc-switch.db 拷过去，或在新机 CC Switch 里重新导入
```

不再需要装 mysql-mcp 到固定目录，也不用给 notion-notes 预装 Python 依赖——路径失效问题从根上消除。

## 验证记录（2026-11-21）

- npx 现拉包：握手成功，15 个 `mysql_*` 工具完整注册
- 环境变量从注册表注入 → `mysql_connect` 成功连到 `39.184.152.5:10061`
- `mysql_query("SELECT 1 AS ok, DATABASE() AS db")` 返回 `{"ok":1,"db":"wttg"}` ✅
- notion-notes 经 `uv run --with` 现拉依赖：握手成功、8 工具齐全、`notion_search` 返回 2 条结果 ✅

## notion-notes 改为全远程执行（2026-12-08）

进一步把 notion-notes 从"本地脚本 + uv 装依赖"改成"uv 直接从 GitHub 拉脚本执行"，本地不再保存运行副本（与 REA 的 `npx -y` 同构，只是 Python 侧对应 `uv run <URL>`）。

| 项目 | 改造前 | 改造后 |
|---|---|---|
| 启动命令 | `uv run --with mcp>=2 --with Pillow python ${USERPROFILE}/.mcp-servers/notion-notes/server.py` | `uv run --with mcp>=2 --with Pillow https://raw.githubusercontent.com/HilbertJeanAngers/CC-Switch-Skills-Repositorie/main/.mcp-servers/notion-notes/server.py` |
| env | 无 | `UV_SYSTEM_CERTS=1`（必需，见下） |
| 代码生效方式 | 同步到本地运行位 | `git push` 到 `main` 后立即生效，无本地同步步骤 |

**`UV_SYSTEM_CERTS=1` 是必需的，不是可选优化。** 本机网络上有代理 CA，uv 默认用内置根证书，对 `raw.githubusercontent.com` 报 `invalid peer certificate: UnknownIssuer`（同期 curl 访问同一 URL 返回 200）。开这个开关让 uv 改用系统证书库才能连通。注意 `UV_NATIVE_TLS` 是同一功能的旧名，已被 uv 标记弃用，勿用。

**行为特征（实测，uv 0.12.0）**

- uv **每次启动都重新联网拉取脚本**，无本地回退：用无效代理模拟断网后立即 tcp 连接失败。因此本机必须能访问 GitHub，断网/被墙时 notion-notes 不可用。
- 环境（依赖）按内容哈希缓存，缓存热时启动约 1.65 秒；首次或依赖变更时更慢。
- 远程脚本与本地脚本行为完全一致：实测握手成功、17 个工具全部注册（含 2026-12-08 新增的 `notion_append_table`、`notion_highlight`）。

**改动落点（三处必须一致）**

1. `C:/Users/123456/.workbuddy/mcp.json`
2. 本仓库 `.mcp-servers/mcp.template.json`
3. `C:/Users/123456/.cc-switch/cc-switch.db` 的 `mcp_servers` 表（`sync_mcp_template.py apply --only notion-notes`）

**注意**：远程模式只认已 push 的 `main` 分支内容。改 `server.py` 后不 push 则配置不会生效；本地 `~/.mcp-servers/notion-notes/` 目录已不再被任何配置引用，仅作历史备份保留，可随时删除。

**不再有"反向分发"这一步**（2026-12-09）：原来会把 `.mcp-servers/*` 复制回 `~/.mcp-servers/` 的 `sync_skills.py` 已删除——CC Switch 现在自己从 git 仓库拉 skill，脚本覆盖会污染它的哈希校验。MCP 代码只认 `main` 分支的 raw URL，本机不需要任何副本。

**日常改完怎么发布**：用 `.tools/publish.py`，一条命令完成 add/commit/push + 远端校验 + （模板有变动时）CC 数据库回填：

```
python "D:/My_Program/Ai Work_Space/My Skills/.tools/publish.py" -m "fix: 说明改了什么"
```

## 关闭代理后的连通性修复（2026-12-09）

关掉本地代理（Clash 7890）后 `notion_search` 全线失败，实测定位到两个独立原因，都已修掉。

**原因一：`api.notion.com` 有一个坏节点，Windows 恰好选中了它**

该域名解析到 `208.103.161.1 / .2 / .17`。其中 `.1` **接受 TCP 连接、在 TLS 握手阶段直接 RST**：

| 目标 | 结果 |
|---|---|
| `.1` | 连续 3 次 `ConnectionResetError` |
| `.2` | 连续 3 次 TLS 1.3 握手成功，带 token 请求返回 `200` |
| `.17` | 同上，`200` |

`urllib.request.urlopen` → `socket.create_connection()` 只要第一个地址 TCP 连上就认为成功，不会换地址重试，TLS 失败即整体失败。curl 反而通，因为它自己会重试其它节点。

**修法**：`server.py` 新增 `urlopen_retry(req, timeout)` —— 先正常请求，失败则解析出所有 IPv4 地址，逐个用「临时固定 `getaddrinfo` 到单一地址」的方式重试，证书仍按原域名校验。`api()` 与 `notion_download_image()` 都改走它。`HTTPError`（4xx/5xx）仍原样抛出，交由原有错误处理。

**原因二：宿主注入的代理端口是死的，且每次会话都换**

本机环境被注入 `https_proxy=http://127.0.0.1:<随机端口>`（观测到 `55698`、`52211`、`59913`），该端口上没有真实代理在监听，MCP 子进程继承后所有外呼都失败。

**修法**：`mcp.json` 与模板的 `env` 增加 `NO_PROXY=*` / `no_proxy=*`，让 urllib 与 uv 都绕过该注入代理。

**验证（2026-12-09，代理全关）**：在 env 中**故意保留**死代理的情况下，按 `mcp.json` 的 `env` 拉起本地源码 —— `initialize` OK、`notion_search` 返回真实页面、总耗时 2.4 秒。

**结论**：这两处修好后，notion-notes **不再依赖任何本地代理**；开代理也不会冲突（`NO_PROXY=*` 让请求始终直连）。

## 工具整合为 5 个统一入口（2026-12-15）

为了减少 MCP 工具数量，把 17 个独立工具合并成 5 个（原内部实现函数与逻辑完全保留，行为不变，仅改工具入口）：

| 新入口 | 覆盖的原工具（action / mode） |
|---|---|
| `notion_search` | 原样保留 |
| `notion_read` | `mode="blocks"` 读块结构；`mode="images"` 找裸图；`mode="style"` 取风格规则 |
| `notion_image` | `action="download"` 下载图片；`action="caption"` 图前插注释 |
| `notion_write` | `action="append"` / `"table"` / `"update"` / `"highlight"` / `"nest"` / `"move"` |
| `notion_manage` | `action="backup"` / `"archive"` / `"restore_page"` / `"delete_blocks"` / `"restore_blocks"` |

配套改动：`skills/notion-course-notes/SKILL.md`、本目录 `README.md`、`STYLE.md` 内的工具调用写法同步更新。仍走远程 raw URL 执行，**push 到 `main` 后新会话生效**。



