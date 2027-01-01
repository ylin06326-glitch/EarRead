**简体中文** | [English](README.en.md)

# 耳读 EarRead

把英文播客、访谈和视频变成 **安卓智能手表上可离线播放的「音频 + 逐句中英字幕」**。

电脑端负责导入、听写、翻译、生成 AI 总结和同步；手表端只做一件事：在不带手机的情况下，抬腕听、看字幕、转表冠调音量。

> 项目定位是个人学习工具。请只处理你有权保存和使用的内容；不要提交 API Key、Cookie、代理地址或其他个人信息。

## 截图

### 电脑端 · 曲库与单集详情

| 曲库（专辑卡片墙） | 单集页（AI 总结 + 逐句字幕） |
| --- | --- |
| ![电脑端曲库](docs/screenshots/pc-library.png) | ![电脑端单集页](docs/screenshots/pc-episode.png) |

### 手表端 · 安卓手表（华为 Watch 3 实测）

| 首页（专辑卡片） | 播放页（逐句英中字幕） |
| --- | --- |
| ![手表首页](docs/screenshots/watch-home.png) | ![手表播放页](docs/screenshots/watch-player.png) |

| 字幕表 | AI 总结页 |
| --- | --- |
| ![手表字幕表](docs/screenshots/watch-transcript.png) | ![手表 AI 总结页](docs/screenshots/watch-summary.png) |

## 功能

### 电脑端（Windows，PySide6）

- **个人曲库**：按专辑分组，封面卡片墙 → 专辑页 → 单集页（TL;DR + 要点 + 逐句英中字幕）
- **导入来源**：拖入本地音频/视频，或粘贴 YouTube、B 站等 yt-dlp 支持的链接
- **字幕**：外部 SRT/VTT → 视频内嵌字幕 → 自动听写
- **听写**：默认云端 Qwen-ASR（约 50 秒静音处切片、并发上传）；也可切本机 Whisper；云端失败会自动回退本机
- **翻译**：OpenAI 兼容的在线 API（内置 DeepSeek / Kimi / 通义千问 / 智谱 / 豆包 / 文心 / 混元 / MiniMax / 硅基流动 / 阶跃星辰预设），或本机离线模型 `Helsinki-NLP/opus-mt-en-zh`
- **AI 总结**：有 API Key 时生成一句总结 + 5~7 条要点；没有 Key 时降级为离线摘录
- **二次编辑**：重新翻译、重新总结、修改所属专辑、删除单集；改完自动补传手表
- **同步**：通过 adb 无线调试推送到手表；支持电脑 ↔ 手表双向对齐，不重传相同音频

### 手表端（Android，纯 Java，无第三方依赖）

- 专辑封面卡片：手指左右滑或转表冠切换
- 播放页：逐句英中字幕、可调倍速、进度环、后台通知、断点续播、蓝牙耳机
- 表冠：无级调音量、滚动字幕、滚动 AI 总结，带轻震动反馈
- 手势：单击播放/暂停，双击重听本句，左滑下一句，上滑字幕表，下滑 AI 总结，右滑返回
- 适用设备：所有 Android 8+ 智能手表；已重点适配并实测华为 Watch 3（466×466 圆屏，Android 10 / API 29），其他安卓手表可按屏幕尺寸和交互方式做适配

## 仓库结构

```text
.
├─ 耳读.bat                  # 双击启动电脑端窗口（Windows）
├─ install_env.ps1           # 创建 .venv、安装依赖、生成 config.json
├─ assets/
│  └─ earread-watch-icon.svg # 品牌图标源文件
├─ docs/
│  └─ screenshots/           # 电脑端与手表端截图
├─ pc-tools/
│  ├─ earread_core.py        # 核心流水线：下载/听写/翻译/总结/打包/adb 推送
│  ├─ earread_gui.py         # PySide6 桌面窗口
│  ├─ podprep.py             # 命令行入口，适合排错
│  ├─ config.example.json    # 配置模板（不含真实密钥）
│  └─ requirements.txt       # Python 依赖
└─ watch-app/                # Android 手表端工程（Kotlin DSL + Java）
```

## 快速开始（电脑端）

### 环境要求

- Windows 10/11，Python 3.10+
- [FFmpeg](https://ffmpeg.org/)（`ffmpeg`、`ffprobe` 在 PATH 中）
- Android platform-tools（`adb` 在 PATH 中，用于连接手表）
- 可选：Chrome/Edge（部分站点需要浏览器 Cookie）、Node.js（部分 YouTube 高清格式需要）
- 手表端 APK：用 Android Studio 打开 `watch-app/` 自行构建

### 安装

```powershell
git clone https://github.com/ylin06326-glitch/EarRead.git
cd EarRead
pwsh -ExecutionPolicy Bypass -File .\install_env.ps1
```

脚本会创建 `pc-tools\.venv`、安装 `requirements.txt` 里的依赖，并在不存在时把 `config.example.json` 复制为 `config.json`。

也可以手动安装：

```powershell
cd pc-tools
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item config.example.json config.json
```

然后双击项目根目录的 `耳读.bat` 启动窗口。

### 配置 API Key

第一次打开窗口后，点左下角 **API 设置**：

1. 选择厂商，Base URL 和默认模型会自动带出
2. 填入你自己的 API Key，点 **测试连接**，保存
3. 不想用在线 API：把翻译切成 **本机离线模型（免费）**，听写切成 **本机 Whisper**；首次使用会下载离线模型（约几百 MB）

`pc-tools/config.json` 只保存在本机，已被 `.gitignore` 忽略。**不要把真实的 `config.json`、Cookie 文件、代理地址或任何 Key 提交到 Git。**

### 连接手表

1. 手表打开：设置 → 开发人员选项 → 打开「HDC 调试」和「通过 WLAN 调试」，记下屏幕上的 `IP:端口`
2. 让电脑和手表连同一个 Wi-Fi
3. 在电脑窗口左下角填入 `IP:端口`（例如 `192.168.1.100:5555`）
4. 状态变成「● 手表已连接」后即可同步；手表息屏后 Wi-Fi 可能断开，亮屏或充电时传更稳

> 安卓手表侧载 APK 通常需要临时停用系统安装包管理器，再安装并恢复。`podprep.py` 和窗口里的「给手表安装耳读 App」会自动处理并恢复，不会把停用状态留在手表上（华为 Watch 3 已实测，其他安卓手表视系统权限而定）。

## 构建手表端 APK

1. 用 Android Studio 打开 `watch-app/` 目录
2. 使用 JDK 17，等待 Gradle 同步（工程使用 Android Gradle Plugin 8.7.3，`compileSdk = 34`，`minSdk = 26`）
3. Build → Build APK(s)
4. 把生成的 APK 放到项目根目录的 `dist/` 下（文件名可为 `EarRead-watch3-debug.apk` 或 `EarRead.apk`），或在窗口里选择/侧载安装

仓库不包含二进制 `gradle-wrapper.jar`、已编译 APK 和图标位图，避免把构建产物和签名材料带进 Git。首次用 Android Studio 或本机 Gradle 生成 wrapper 即可。

## 使用说明

### 导入内容

- **本地文件**：把音频/视频拖进窗口，或点选文件。支持 mp3 / m4a / wav / flac / ogg / opus / aac 和 mp4 / mkv / mov / webm / m4v 等
- **字幕**：同名 `.srt` / `.vtt` 会自动配对；视频内嵌字幕也会识别；没有字幕时自动听写
- **链接**：在窗口的链接输入框粘贴 yt-dlp 支持的站点链接；开启「复制链接自动下载」后，浏览器里复制的链接也会被自动接住

视频只保留音轨和字幕，不保留画面——手表屏幕和电池都不适合解码视频。

### 常见配置项

| 字段 | 说明 |
| --- | --- |
| `translator` | `api` 在线翻译 / `offline` 本机离线模型 / `none` 不翻译 |
| `api.provider` | 预设厂商 key，如 `qwen`、`deepseek`、`kimi` |
| `api.api_key` | 你自己的 API Key；**不要提交** |
| `asr_engine` | `cloud` 云端 Qwen-ASR / `local` 本机 Whisper |
| `watch_addr` | 上次连接的手表 `IP:端口`，自动重连用 |
| `proxy` | 可选，代理地址；下载 YouTube 时可能需要 |
| `cookies_browser` | 可选，`chrome` / `edge` / `firefox`，用于部分站点需要登录的内容 |
| `auto_clipboard` | 是否自动接收剪贴板里的链接 |

### 命令行排错

```powershell
cd pc-tools
.\.venv\Scripts\python.exe podprep.py doctor
.\.venv\Scripts\python.exe podprep.py build "某文件.mp3" --engine offline
.\.venv\Scripts\python.exe podprep.py push --pending
.\.venv\Scripts\python.exe podprep.py watch connect 192.168.1.100:5555
.\.venv\Scripts\python.exe podprep.py watch install
```

## 隐私与合规

- **不包含任何密钥或 Cookie**：仓库只提供 `config.example.json` 模板；所有 Key、Cookie、代理、手表 IP 都由使用者在本机填写
- **数据留在本地**：曲库、缓存、同步状态都在本机；手表端完全离线
- **不要上传**：`config.json`、`yt_cookies*.txt`、`yt_chrome_profile/`、`pushed.json`、`pending_deletes.json`、`library.json`、`episodes/`、`downloads/`、签名文件（`*.keystore` / `*.jks`）
- **版权**：只下载/处理你有权保存的内容，仅用于个人学习；不要把受版权保护的视频或字幕重新分发
- **平台条款**：YouTube、B 站等站点各有服务条款，部分内容需要登录 Cookie；请遵守相应规则，不要绕过付费或 DRM

## 已知限制

- 适用于所有 Android 8+ 智能手表，已针对华为 Watch 3 的 466×466 圆屏和旋转表冠做完整适配与实测；其他安卓手表可安装使用，不同屏幕形状/尺寸和表冠事件可能需要小幅适配
- 电脑端目前是 Windows 版（PowerShell 安装脚本 + `耳读.bat`）；macOS/Linux 需要自行处理依赖与 adb
- YouTube 在中国大陆通常需要代理；部分内容还需要登录 Cookie 或 Node.js
- 手表端 release 构建目前沿用 debug 签名配置，正式分发前请自行配置签名
- 尚未提供手机端 App 和 iOS 端

## 致谢

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / Whisper
- [Helsinki-NLP opus-mt-en-zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh)
- 通义千问 Qwen-ASR 与各 OpenAI 兼容模型服务
- PySide6、FFmpeg、Android platform-tools

## License

[MIT](LICENSE)
