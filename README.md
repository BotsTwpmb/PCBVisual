# PCBVisual

PCBVisual 是一套 Mac 状态屏。macOS 上的 Python Agent 采集系统、播放和 AI 工具状态，提供 800×480 网页预览。Mac 蓝牙转发程序将状态发送到微雪 ESP32-S3-Touch-LCD-4.3 标准版。只启动 Agent 也能使用网页。

| 路径 | 内容 |
| --- | --- |
| [`mac-status-agent/`](mac-status-agent/) | Python Agent、单文件网页、配置、启动脚本和测试 |
| [`mac-status-agent/guest/`](mac-status-agent/guest/) | 可选的 Parallels 来宾 Claude Code 状态栏采样脚本 |
| [`firmware/`](firmware/) | ESP-IDF 固件、LVGL 触屏界面、分区表和组件锁文件 |
| [`firmware/mac-bridge/`](firmware/mac-bridge/) | macOS Core Bluetooth 转发 App 源码、构建脚本和 launchd 模板 |

## 启动网页

在 macOS 上准备 Python 3.11 或更新版本。从项目根目录执行：

```sh
cd mac-status-agent
./run.sh
```

`run.sh` 使用已装有 `psutil` 的兼容解释器。找不到时会创建 `.venv` 并安装 `requirements.txt`。首次安装依赖可能需要联网。打开[本地网页](http://127.0.0.1:8765/)，或者从 `GET /api/status` 获取 JSON。数据契约和可选 launchd 启动方式见 [Agent 文档](mac-status-agent/README.md)。

## 数据源与配置

- 默认在 `127.0.0.1:8765` 提供本地 HTTP 接口，地址和端口在 [`config.toml`](mac-status-agent/config.toml) 中。蓝牙转发程序读取该默认地址。接口会包含本机任务、进程和播放信息，日常使用保持回环绑定。
- Codex 使用本机已登录的 CLI。需显示 DeepSeek 余额时，通过环境变量或 `mac-status-agent/.env` 提供 `DEEPSEEK_API_KEY`。
- Claude Code 的可选接入使用 Parallels 来宾的本地状态栏采样。安装方法见 [Claude 和 AGY 配置](mac-status-agent/README.md#claude-和-agy)。Antigravity（AGY）的额度和部分用量依赖本机 CodexBar，任务状态来自本机会话及进程。
- 系统采集使用 `psutil`。有 `macmon` 时可采集硬件读数，有 `nowplaying-cli` 时可采集音乐元数据。未配置或没有有效读数时，相应区域显示不可用或缺测。

网页与实体屏均有 Overview、Agents 和 Details 三页。显示内容包括额度、Token 和费用估算、任务状态、系统指标、播放状态，以及太平洋和 UTC+8 的当地时间与日期。可用数据取决于各数据源。

## 接入实体屏

使用 ESP-IDF 5.5.4 构建并通过开发板的 UART 口刷写。刷写步骤、串口选择和板子供电见[固件文档](firmware/README.md#固件)。在 Mac 启动 Agent 后，从项目根目录执行：

```sh
open "$(firmware/mac-bridge/build.sh)"
```

构建转发 App 需要 macOS 的 Xcode Command Line Tools。首次运行允许 App 使用蓝牙，如系统要求配对码，输入屏幕显示的六位数字。日常状态更新通过蓝牙完成。

## 本地测试与第三方材料

在已有 `pytest` 和 `psutil` 的 Python 环境中，从 `mac-status-agent/` 运行 `python -m pytest tests/`。测试使用本地样例，HTTP 测试使用回环地址，无需真实账号。

- 微雪显示驱动的 Apache 2.0 许可证及版权通知在 [`firmware/vendor/LICENSE`](firmware/vendor/LICENSE)。
- 固件中文字体的 SIL Open Font License 和版权通知在 [`OFL-Noto-CJK.txt`](firmware/main/fonts/OFL-Noto-CJK.txt)。
