# Mac 状态 Agent

为 800×480 桌面状态屏提供 Mac 数据源和等比缩放的网页预览。运行时只依赖 Python 3.11+ 和 `psutil`。Agent 只读采集，launchd 开机登录自启为可选项。

## 启动

```sh
cd /path/to/PCBVisual/mac-status-agent
./run.sh
```

打开 [网页预览](http://127.0.0.1:8765/)，或执行下面的命令查看 JSON。

```sh
curl -fsS http://127.0.0.1:8765/api/status
```

`run.sh` 优先使用项目 `.venv`，其次查找已经安装 `psutil` 的 Python，也会检查 Anaconda 的常见安装位置。找不到时会创建项目虚拟环境并安装 `requirements.txt`。也可以用 `PYTHON=/绝对路径/python3 ./run.sh` 显式指定解释器。端口已占用时，先打开预览确认是否已在运行。前台实例可在启动它的终端用 Ctrl+C 停止。

通过环境变量或 `mac-status-agent/.env` 配置 `DEEPSEEK_API_KEY`。环境变量优先，`.env` 只读取该键并已加入 `.gitignore`。已运行的实例会在下次余额采集时重读 `.env`，通常在 5 分钟内。若要为 launchd 提供此键，使用 `.env`，并将权限设为 `chmod 600 .env`。

可选本机工具如下。缺少某个工具时，相应数据会显示 N/A，其他采集会继续。

```sh
brew install macmon
brew install nowplaying-cli
```

Codex 优先通过安装在 PATH 中的 `codex app-server` 注册并读账号和限额，按窗口时长匹配 5 小时和周配额。根据 `~/.codex/config.toml` 判断 provider，检测到中转会补充 `source_note`。子进程使用临时 Codex 数据目录，只开放启动需要的临时写入路径，原有凭据文件和临时凭据入口均只读。普通 RPC 失败时才用原有 `auth.json` 请求官方 HTTPS 额度接口。禁止携带凭据跨 HTTP 跳转。429 时直接退避。页面和接口只公布套餐、额度与重置时间等状态字段。[Codex app-server 协议](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md)

## JSON 契约 v1

`system.clocks` 每秒采样一次，`utc`、`utc_plus_8`、`pacific` 为同一时刻的 `HH:MM:SS`。`sampled_at` 记录 UTC 采样时间，`pacific_zone` 根据 `America/Los_Angeles` 返回 `PST` 或 `PDT`。`pacific_date` 和 `utc_plus_8_date` 记录各自的 `YYYY-MM-DD` 日期。

默认以明文 HTTP 监听 `127.0.0.1:8765`。`GET /` 返回单文件网页，`GET /api/status` 返回 UTF-8 JSON，响应不缓存。固件可继续使用此版本契约。

| 顶层字段 | 类型或数据含义 |
| --- | --- |
| `schema_version` | 整数 `1` |
| `updated_at` | 任一采集模块最近发布结果的 UTC ISO 8601 时间 |
| `codex` | 套餐 `plan_type`，`five_hour` 和 `weekly` 窗口，每个包含 `remaining_percent` 和 UTC `reset_at`。来源 `source` 为 `app_server` 或 `wham`，另有 `source_note`。`token_usage` 包含 `status`、累计 `lifetime_tokens`、`daily` 日期数组及 `error`。常规每 600 秒 |
| `deepseek` | `currency`、数字 `total_balance`、布尔值 `is_available` 及 `balances` 币种余额数组。总览优先选 CNY，CNY 小于 10 时警示。每 300 秒 |
| `tasks` | `items` 最多 6 条，按 CPU 降序。每项包含 `pid`、最多 40 字符的进程名 `command`、`runtime_seconds`、`cpu_percent` 和 `memory_percent`。每 2 秒 |
| `codex_tasks` | 活动任务数 `count`、待回复数 `waiting_count`、最多四项 `items` 和最近 30 分钟内最多两项 `recent_items`。每项包含 `title`、`state`、`elapsed_seconds` 和 `finished_ago_seconds`。任务标记状态由 `activity_state` 给出，优先级依次为待回复、执行中、最近 2 分钟有完成任务、空闲。每 2 秒 |
| `claude` | Parallels 来宾 Claude Code 原生状态栏提供的 `five_hour` 和 `weekly` 额度。每个窗包含剩余百分比、UTC `reset_at` 和供显示的太平洋重置时间 `reset_at_pacific`。`sampled_at` 为原始样本时间。每 15 秒读取来宾本地快照 |
| `claude_tasks`、`agy_tasks` | 活动会话或进程的 `count` 和最多 6 条 `items`。Claude 来宾会话每 5 秒，AGY 宿主进程和桌面会话每 2 秒。每项含 `title`、`state` 和可用时的 `pid`、`elapsed_seconds` |
| `antigravity` | CodexBar 读取的 Antigravity 实测额度。每项包含 `title`、`remaining_percent`、`window_minutes` 和 `reset_at`。每 300 秒 |
| `system` | `cpu_percent`、`gpu_percent`、`memory_percent`、`memory_used_gb`、`memory_total_gb`、`upload_bytes_per_second`、`download_bytes_per_second`、`cpu_power_w`、`gpu_power_w`、电源和采集状态，以及 `disk_percent`、`disk_used_gb`、`disk_free_gb`、`disk_total_gb`。Mac 磁盘每 30 秒独立查询启动卷，以十进制 GB 显示。`disk_free_gb` 表示 macOS 可按需腾出的空间与当前空闲空间之和，`disk_used_gb` 是总量减去可用量。基本系统采集每秒一次，macmon 独立采样 |
| `codex_cost` | 本机 Codex 会话日志估算的 API 等价费用。`currency` 为 `USD`，`sessions` 为近 30 天内参与统计的会话文件数，`daily` 为 30 个本地日期槽，每项包含 `date`、`usd`、`tokens`（输入加输出）和 `unpriced_requests`。每 300 秒 |
| `music` | `title`、`artist`、`album`、`playback_rate`、`duration_seconds`、`elapsed_seconds`、UTC `sampled_at`、`playback_state` 和位置来源 `position_source`。位置来源为 `reported`、`estimated` 或 `null`。每 2 秒 |

每个模块都有 `status`、`updated_at` 和 `error`。模块状态包括 `ok`、`unavailable`、`error`，Claude 的历史快照还可标记为 `stale`。模块 `updated_at` 是当前有效采样的 UTC ISO 8601 时间。失败结果带摘要，时间戳和未知数值为 `null`，列表为空。成功但仅返回一个 Codex 窗口时，缺失窗口对象的两个字段均为 `null`。账号只返回周窗口时，5 小时栏显示 N/A，Codex 模块保持 `ok`。Codex 429 后尝试间隔按 1200、2400、3600 秒递增，非限流结果恢复至 600 秒。

Token 用量读取同一个只读 app-server 的 `account/usage/read`。累计值是官方账号统计，额度百分比使用独立的官方窗口读数。最近 7 个日槽以官方返回的最新日期为终点，每项包含原始日历日期 `date` 和整数或 `null` 的 `tokens`。未返回的日期在页面标为缺测，明确返回的 0 仍显示为 0。点击柱子切换日期。Token 查询不可用时，仍展示成功读取的额度。HTTP 备用接口只提供额度。 [Codex app-server 协议](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md)

Codex 当前任务依据同一用户的本机 Codex 进程仍打开的会话文件及其最新任务生命周期事件。结构化提问未答复时显示「待回复」，匹配答复后恢复运行状态，结束和中止事件进入近期记录。标题来自本机会话索引，缺少标题时使用项目文件夹名。Codex 重置时间在网页与实体屏上均换算成北京时间，JSON 中仍为 UTC。

### Claude 和 AGY

网页的 `Agents` 页显示 Parallels 来宾的 Claude 额度和会话。首页的 `Claude` 任务筛选可查看 Claude Code 会话。JSON 仍用 `remaining_percent` 发送剩余百分比。`AGY` 标签显示宿主的 CLI 进程和持有会话锁的 Desktop 会话。采集器用会话 ID 从 AGY 的本地摘要库读取标题。没有相应标题时，CLI 显示工作目录名，Desktop 显示应用名称。`Process` 和 `Open` 表示本地进程存在或会话已打开。Claude 使用原生会话状态显示 `Running`、`Needs reply` 或 `Idle`，缺少状态时显示 `Process`。

在 `mac-status-agent/` 中执行 `python3 guest/install-claude-statusline.py --vm "你的虚拟机名称"` 可安装或更新来宾额度采样器。把 `config.toml` 的 `[claude].vm` 填为同一个来宾名称。省略该项时，Agent 按代码中的默认名称 `macOS` 查找。采样器先保存 Claude Code 正常使用时交给原生状态栏的百分比和重置时间，再把原始输入交还原状态栏脚本。它仅在来宾本地缓存额度，Agent 经 Parallels Tools 读取。超过 15 分钟无新数据时，已知重置时间且尚未到期的窗口标为 `Last sample`（`status: stale`）。到期窗口显示 `N/A`。如需卸载，从来宾 `~/.local/share/pcbvisual/settings.before-statusline.json` 恢复 `statusLine` 字段。 [Claude Code 状态栏字段](https://code.claude.com/docs/en/statusline#rate-limit-fields)

Antigravity 默认复用本机 CodexBar 的 Local / CLI 来源。该模式会尝试读取桌面服务，也可能回退到已登录的 `agy` 会话。窗口当前缺测显示 `N/A`。要固定使用同一个账号，可先在 CodexBar 登录所需的 Google 账号，然后在本项目的 `config.toml` 指定该账号，重启 Agent。配置为 CodexBar 的账号标签。Agent 从 PATH 查找 `codexbar`，也会在系统或用户的 `Applications` 目录查找 CodexBar App 内置的 CLI。 [CodexBar 的 Antigravity 取数说明](https://github.com/steipete/CodexBar/blob/main/docs/antigravity.md)

```toml
[antigravity]
account = "CodexBar 中的账号标签"
```

网页和实体屏共用 800×480 布局。`Overview` 顶部集中展示 Codex 用量与周额度、Claude Code 已用额度、AGY 剩余额度和 DeepSeek 余额。中间双栏是任务，底部是系统和播放。`Agents` 显示 Claude 已用额度和 Claude、AGY 会话。`Details` 展示 AGY 额度、磁盘、每日 Token 和费用、Mac 进程。点首页的 Claude Code 或 AGY 卡可直达对应明细。顶栏显示太平洋时间（`PST` 或 `PDT`）和 `UTC+8`，时钟旁分别显示当地区域的月日。Claude 的额度重置按重置时刻采用 `PST` 或 `PDT`。点击底部页签或在页签上按左右方向键切换。网页可用 `?theme=light` 或 `?theme=dark` 固定主题。CPU 和网络趋势保留本次打开网页后最近 30 个样本。CPU 功耗只在有读数时显示。

两个界面的首页都可切换 `Codex`、`Claude`、`AGY` 和 `Mac` 任务列表。用量卡可切换 `Token` 和 `USD`，点柱子或日期查看当天的数值。Token 图按官方统计日显示，USD 图使用本机费用的日期。切换时若另一份统计也有已选日期，会保留它。

Claude Code 和 AGY 卡片还显示含当天的近七个本地日历日 Token 总数，每五分钟刷新。Claude Code 从 Parallels 来宾的原生 `projects` 会话 JSONL 汇总输入、缓存写入、缓存读取和输出 Token，按请求与消息标识去除流式重复记录。AGY 复用宿主 CodexBar 的 `cost --provider antigravity --days 7` 本地历史。其进程禁止联网及写文件，Agent 只提取用量、费用和覆盖状态。`/api/status` 的 `claude_tokens`、`agy_tokens` 发布整数总数、按日汇总、来源和 `partial`。`partial` 表示已读到的记录覆盖不完整，缺测时显示 `N/A`。 [Claude Code 日志统计口径](https://github.com/steipete/CodexBar/blob/main/docs/claude.md#cost-usage-local-log-scan) · [Antigravity 本地 Token 历史](https://github.com/steipete/CodexBar/blob/main/docs/antigravity.md#local-token-history)

两张卡的美元使用同一七日窗口。Claude Code 按已知模型的公开 API 标价分别计输入、输出、5 分钟和 1 小时缓存写入及缓存读取。AGY 使用 CodexBar 返回的已计价部分。`API est.` 表示 API 标价估算，`Known` 表示已知成本小计，`/api/status` 中对应 `usd` 和 `cost_partial`。美元显示两位小数，达到千以上使用 K、M、B 或 T，极大金额使用科学记数。网页悬停可看未缩写金额。 [Anthropic API 价格](https://platform.claude.com/docs/en/about-claude/pricing)

顶栏显示 Codex 和 Claude Code 的任务状态，待回复优先于运行中，刚结束在无活跃任务时显示。琥珀色 `! Needs reply`、亮蓝色 `> Running`、浅紫色 `OK Just finished` 同时更新边缘柔光。待回复的任务行有底色。

Token 卡片右上角可在 Token 和美元之间切换，选择会保存在当前浏览器。Token 来自官方账号统计。美元来自 `codex_cost`，读取 `~/.codex/sessions/**/*.jsonl` 和 `~/.codex/archived_sessions/*.jsonl`（设置了 `CODEX_HOME` 时改读该目录），只解析 `token_count`、`turn_context` 两类记录，不读取提示词和回复内容。计价沿用 CodexBar 的本机日志方法：缓存输入是输入的子集，推理 Token 计入输出，单次请求输入超过 272K 时使用长上下文单价，按累计值的增量去重，同名的归档副本只计一次。单价表内置于 `agent/cost.py`，未知模型不估价，计入 `unpriced_requests`，页面在当天金额后标 `+`。可在 `config.toml` 覆盖或补充单价，单位为每百万 Token 美元。美元只统计这台 Mac 上的会话，是 API 等价估算，不是订阅账单。 [CodexBar 用量文档](https://github.com/steipete/CodexBar/blob/main/docs/codex.md#cost-usage-local-log-scan)

```toml
[codex_cost.prices."gpt-5.5"]
input = 5
cached = 0.5
output = 30
```

进程筛选限于当前用户。符合关键词，或连续两次有效 CPU 样本均超过 5% 的非系统进程可以进入清单。CPU 为 psutil 的每进程占用，多线程进程可以超过 100%。进程参数不进入接口。系统首帧没有速率和总 CPU 的有效采样，内存 GB 用十进制单位，网页根据速率切换 KB/s 和 MB/s。功耗有缺失、非正数或连续五次完全相同时显示 N/A，后者用于识别疑似冻结的计数器。[macmon JSON 输出说明](https://github.com/vladkens/macmon#json-output)

音乐栏显示当前曲名、歌手、播放状态及进度。数据来自 macOS Now Playing 的六个指定字段。已知位置随播放采样时间外推，暂停时保持位置。若 QQ 音乐没有报告有效位置，Agent 观察到切歌或开始播放并确认正在播放后启动计时，JSON 保留 `position_source`。中途启动且无位置时，显示已知总时长。网页每秒拉取，显示延迟还受 2 秒采集周期影响。

GPT‑6.2 Sol、Astra 使用官方标准 API 单价，并按长上下文规则计算。ChatGPT 登录会话里的 `codex-auto-review` 费用为零。未来出现未定价模型时，保留已计价金额，界面显示 `Known` 或 `Unpriced`。 [OpenAI API 定价](https://developers.openai.com/api/docs/pricing) · [Codex 自动审查费用说明](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan)

Mac 上的蓝牙转发程序从 `http://127.0.0.1:8765/api/status` 取数，再发送给微雪实体屏。启用转发时保留这个绑定地址和端口。首次刷写、配对与供电方式见 [实体屏说明](../firmware/README.md)。

## 登录后自动启动

模板在 `launchd/local.mac-status-agent.plist`。它以当前用户身份在图形会话登录时启动，符合 Now Playing 的会话要求。首次先用前台命令验证依赖并关闭前台实例，避免占用同一端口。以下命令会生成用户级 LaunchAgent，无需 sudo。

```sh
cd /path/to/PCBVisual/mac-status-agent
mkdir -p "$HOME/Library/LaunchAgents"
python3 - <<'PYINSTALL'
import plistlib
from pathlib import Path

root = Path.cwd()
agent = plistlib.loads((root / "launchd/local.mac-status-agent.plist").read_bytes())
agent["ProgramArguments"] = [str(root / "run.sh")]
agent["WorkingDirectory"] = str(root)
target = Path.home() / "Library/LaunchAgents/local.mac-status-agent.plist"
with target.open("wb") as output:
    plistlib.dump(agent, output)
PYINSTALL
plutil -lint "$HOME/Library/LaunchAgents/local.mac-status-agent.plist"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.mac-status-agent.plist"
```

状态可用 `launchctl print "gui/$(id -u)/local.mac-status-agent"` 查看。停止已加载的服务可用 `launchctl bootout "gui/$(id -u)/local.mac-status-agent"`，取消未来登录自启则将相应 plist 移出 `~/Library/LaunchAgents`。再次调试时可直接在终端运行 Agent。

## 测试

`pytest` 是测试工具。解析样例放在 `tests/fixtures/`，整个测试套件无需真实账户和联网。测试中的 HTTP 服务仅监听本机临时端口。

```sh
python -m pytest tests/
```
