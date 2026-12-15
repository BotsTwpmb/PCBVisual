# PCBVisual 实体屏

适配微雪 ESP32-S3-Touch-LCD-4.3 标准版，分辨率 800×480。实体屏通过蓝牙接收 Mac 状态数据，约每两秒更新有变化的读数，数据中断后最多八秒清除旧读数。顶栏显示 `PST` 或 `PDT`、`UTC+8` 及各自的日期。主页显示 Codex 任务、周额度、累计 Token 和 DeepSeek。上滑一次可查看 Parallels 的 Claude 5 小时及全模型周额度的已用百分比、太平洋重置时间（`PST` 或 `PDT`），以及 Claude 和 AGY 会话。AGY 显示原生标题。再上滑一次可查看 Antigravity 额度、北京时间重置时间、近七日 Token 和 `API est.`、Mac 进程。Token 使用 `B`、`M`、`K`。

每页的屏幕边缘用向内渐淡的柔光提示 Codex 和 Claude 任务状态。琥珀色表示待回复，亮蓝色表示执行中，浅紫色表示刚完成，空闲时熄灭。明细页的 `Disk` 显示 Mac 启动盘的已用比例、已用与总容量及可用 GB。可用容量包含 macOS 可按需释放的空间，实体屏按整 GB 显示。

## 使用

1. 启动 Mac Agent，保留它的默认接口 `http://127.0.0.1:8765/api/status`。再打开蓝牙转发 App。首次运行时允许转发 App 使用蓝牙。若系统提示输入配对码，填写屏幕右上角显示的六位数字。
2. 首次可用下面的命令构建并打开转发 App。之后可直接打开 `firmware/.local/PCBvisual Bridge.app`。
3. 屏幕显示 `Online` 和真实读数后，用 5V USB 充电器接板上标着 `USB` 的口供电。日常更新通过蓝牙，`UART` 口用于刷写和查看日志。

从工作区根目录重新构建和打开 Mac 转发程序：

```sh
open "$(firmware/mac-bridge/build.sh)"
```

转发程序使用 Core Bluetooth，从 Mac 本地接口读取屏幕所需字段，经已配对的加密连接发送。配对保存在屏幕的 NVS 中。

### 登录自启

换 Mac 或移动项目时，先构建转发 App。参考 [`local.pcbvisual.bridge.plist`](mac-bridge/local.pcbvisual.bridge.plist)，把 `__FIRMWARE_ROOT__` 替换为 `firmware` 的实际绝对路径，将文件放到 `~/Library/LaunchAgents/`。首次安装后执行 `launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.pcbvisual.bridge.plist"`。服务通过 Launch Services 在图形登录后打开 App。App 意外退出时，服务会重新启动它。应用日志写入 `firmware/.local/bluetooth.log`。

## 固件

项目使用 ESP-IDF 5.5.4。安装工具链后，从 PCBVisual 根目录构建。首次构建可能需要下载 `dependencies.lock` 所列组件。刷写时将板上 UART 口接到 Mac，并把示例中的串口替换为实际设备路径。

```sh
. /path/to/esp-idf/export.sh
idf.py -C firmware build
ls /dev/cu.*
# 将变量设为刚识别出的实际串口路径
BOARD_PORT=/path/to/serial-device
idf.py -C firmware -p "$BOARD_PORT" flash
```

串口随 USB 连接变化。刷写会覆盖板上现有程序。需要保留原程序时，请先在本地备份该板的闪存。

播放栏和任务名使用 18 px 的 Noto Sans CJK 位图，覆盖常用简体、繁体和假名。字体随固件构建，无需另装工具。字库由 Noto Sans CJK SC 2.004 使用 `lv_font_conv@1.5.3` 生成，生成参数在字体源码首部，原始 OTF 的 SHA-256 为 `2c76254f6fc379fddfce0a7e84fb5385bb135d3e399294f6eeb6680d0365b74b`。 [字库来源](https://github.com/notofonts/noto-cjk/tree/main/Sans/OTF/SimplifiedChinese) · [字体许可证](main/fonts/OFL-Noto-CJK.txt)

LCD、GT911 触摸及 CH422G 背光驱动来自微雪同型号示例 commit `a15f116bd50d2ddd22d30c256780596679fcf788`。应用采用 LVGL 9.5.0 和 NimBLE。 [微雪工程示例](https://github.com/waveshareteam/ESP32-S3-Touch-LCD-4.3/tree/a15f116bd50d2ddd22d30c256780596679fcf788/examples/ESP-IDF/09_lvgl_v9_demo) · [Espressif 闪存指南](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/esptool/basic-commands.html)

## 播放进度

播放栏显示 `Playing`、`Paused` 或 `No track`。QQ 音乐有时只向 macOS 上报曲名、总时长和播放标记，播放位置始终是 0。设备启动时若已经在播，会显示已知总时长，当前位置暂显示 `--:--`。Agent 观察到切歌后，等到确认播放再启动本地计时。收到播放器提供的有效位置后以实测位置为准。计时会随暂停停止，缺少真实位置时无法校准拖动进度条后的跳转。
