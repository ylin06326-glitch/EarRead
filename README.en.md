[简体中文](README.md) | **English**

# EarRead

Turn English podcasts, interviews, and videos into **offline audio with sentence-by-sentence English–Chinese subtitles for Android smartwatches**.

The desktop app imports content, transcribes it, translates it, generates AI summaries, and syncs everything to the watch. The watch app does one thing: let you listen, read subtitles, and adjust volume with the rotating crown — without carrying a phone.

> This is a personal learning tool. Only process content you have the right to save and use. Never commit API keys, cookies, proxy addresses, or other personal information.

## Screenshots

### Desktop · Library and episode details

| Library (album card wall) | Episode page (AI summary + sentence subtitles) |
| --- | --- |
| ![Desktop library](docs/screenshots/pc-library.png) | ![Desktop episode page](docs/screenshots/pc-episode.png) |

### Watch · Android watch (tested on Huawei Watch 3)

| Home (album cards) | Player (sentence-by-sentence subtitles) |
| --- | --- |
| ![Watch home](docs/screenshots/watch-home.png) | ![Watch player](docs/screenshots/watch-player.png) |

| Transcript list | AI summary |
| --- | --- |
| ![Watch transcript](docs/screenshots/watch-transcript.png) | ![Watch AI summary](docs/screenshots/watch-summary.png) |

## Features

### Desktop (Windows, PySide6)

- **Personal library**: grouped by album — album card wall → album page → episode page (TL;DR + key points + sentence-by-sentence English–Chinese subtitles)
- **Import sources**: drag in local audio/video, or paste a link supported by yt-dlp (YouTube, Bilibili, etc.)
- **Subtitles**: external SRT/VTT → embedded video subtitles → automatic transcription
- **Transcription**: cloud Qwen-ASR by default (split at silence every ~50 seconds, uploaded concurrently); can switch to local Whisper; falls back to local Whisper if cloud transcription fails
- **Translation**: any OpenAI-compatible online API (built-in presets for DeepSeek, Kimi, Qwen, Zhipu GLM, Doubao, ERNIE, Hunyuan, MiniMax, SiliconFlow, StepFun), or the local offline model `Helsinki-NLP/opus-mt-en-zh`
- **AI summary**: with an API key, generates a one-sentence summary + 5–7 key points; without a key, falls back to an offline extract
- **Re-editing**: retranslate, regenerate summary, move to another album, or delete an episode; changes are synced back to the watch automatically
- **Sync**: push to the watch over adb wireless debugging; two-way desktop ↔ watch reconciliation without re-uploading identical audio

### Watch (Android, pure Java, no third-party dependencies)

- Album cover cards: swipe left/right or rotate the crown to switch
- Player: sentence-by-sentence English–Chinese subtitles, playback speed control, progress ring, background notification, resume playback, Bluetooth headphones
- Crown: continuous volume control, transcript scrolling, AI summary scrolling, with light haptic feedback
- Gestures: tap to play/pause, double-tap to replay the current sentence, swipe left for next sentence, swipe up for transcript, swipe down for AI summary, swipe right to go back
- Supported devices: all Android 8+ smartwatches; fully adapted and tested on Huawei Watch 3 (466×466 round screen, Android 10 / API 29). Other Android watches may need minor layout or input adaptation

## Repository structure

```text
.
├─ 耳读.bat                  # Double-click to launch the desktop app (Windows)
├─ install_env.ps1           # Create .venv, install dependencies, generate config.json
├─ assets/
│  └─ earread-watch-icon.svg # Brand icon source
├─ docs/
│  └─ screenshots/           # Desktop and watch screenshots
├─ pc-tools/
│  ├─ earread_core.py        # Core pipeline: download/transcribe/translate/summarize/package/adb push
│  ├─ earread_gui.py         # PySide6 desktop window
│  ├─ podprep.py             # CLI entry point for troubleshooting
│  ├─ config.example.json    # Config template (no real keys)
│  └─ requirements.txt       # Python dependencies
└─ watch-app/                # Android watch project (Kotlin DSL + Java)
```

## Quick start (desktop)

### Requirements

- Windows 10/11, Python 3.10+
- [FFmpeg](https://ffmpeg.org/) (`ffmpeg` and `ffprobe` available in `PATH`)
- Android platform-tools (`adb` available in `PATH`, used to connect to the watch)
- Optional: Chrome/Edge (browser cookies for some sites), Node.js (some high-resolution YouTube formats)
- Watch APK: open `watch-app/` in Android Studio and build it yourself

### Install

```powershell
git clone https://github.com/ylin06326-glitch/EarRead.git
cd EarRead
pwsh -ExecutionPolicy Bypass -File .\install_env.ps1
```

The script creates `pc-tools\.venv`, installs the dependencies from `requirements.txt`, and copies `config.example.json` to `config.json` if it does not already exist.

Manual installation:

```powershell
cd pc-tools
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item config.example.json config.json
```

Then double-click `耳读.bat` in the project root to launch the desktop window.

### Configure an API key

When the window opens, click **API 设置** (API Settings) in the lower-left corner:

1. Choose a provider — the Base URL and default model are filled in automatically
2. Enter your own API key, click **测试连接** (Test connection), and save
3. To avoid online APIs: switch translation to **本机离线模型（免费）** (local offline model, free) and transcription to **本机 Whisper** (local Whisper). The first run downloads the offline models (a few hundred MB)

`pc-tools/config.json` stays on your machine and is ignored by `.gitignore`. **Never commit your real `config.json`, cookie files, proxy addresses, or any API key.**

### Connect the watch

1. On the watch: Settings → Developer options → enable **HDC debugging** and **Wireless debugging over WLAN**, then note the `IP:port` shown on screen
2. Connect the computer and watch to the same Wi-Fi network
3. Enter `IP:port` in the lower-left corner of the desktop window (for example, `192.168.1.100:5555`)
4. Once the status shows **● 手表已连接** (watch connected), you can sync. Wi-Fi may disconnect when the watch screen turns off; syncing while the screen is on or while charging is more reliable

> Sideloading an APK on an Android watch usually requires temporarily disabling the system package installer, installing the APK, and re-enabling it. `podprep.py` and the **给手表安装耳读 App** (Install EarRead on watch) button handle this automatically and restore the installer afterward (tested on Huawei Watch 3; behavior on other watches depends on system permissions).

## Build the watch APK

1. Open the `watch-app/` directory in Android Studio
2. Use JDK 17 and wait for Gradle sync (Android Gradle Plugin 8.7.3, `compileSdk = 34`, `minSdk = 26`)
3. Build → Build APK(s)
4. Place the generated APK under `dist/` in the project root (for example, `EarRead-watch3-debug.apk` or `EarRead.apk`), or select/sideload it from the desktop window

The repository does not include the binary `gradle-wrapper.jar`, compiled APKs, or bitmap icons, so build artifacts and signing material do not end up in Git. Generate the wrapper with Android Studio or your local Gradle installation on first build.

## Usage

### Importing content

- **Local files**: drag audio/video into the window, or choose files manually. Supported formats include mp3 / m4a / wav / flac / ogg / opus / aac and mp4 / mkv / mov / webm / m4v
- **Subtitles**: same-name `.srt` / `.vtt` files are paired automatically; embedded video subtitles are detected too; if there are no subtitles, EarRead transcribes the audio
- **Links**: paste a yt-dlp-supported URL into the link box; with **复制链接自动下载** (auto-download copied links) enabled, links copied in your browser are detected automatically

Videos keep only the audio track and subtitles — the watch screen and battery are not suited to video decoding.

### Common config fields

| Field | Description |
| --- | --- |
| `translator` | `api` online translation / `offline` local model / `none` no translation |
| `api.provider` | Preset provider key, such as `qwen`, `deepseek`, `kimi` |
| `api.api_key` | Your own API key; **never commit it** |
| `asr_engine` | `cloud` Qwen-ASR / `local` Whisper |
| `watch_addr` | Last connected watch `IP:port`, used for automatic reconnection |
| `proxy` | Optional proxy address; may be needed for YouTube downloads |
| `cookies_browser` | Optional: `chrome` / `edge` / `firefox`, for sites that require login |
| `auto_clipboard` | Whether to accept links automatically from the clipboard |

### CLI troubleshooting

```powershell
cd pc-tools
.\.venv\Scripts\python.exe podprep.py doctor
.\.venv\Scripts\python.exe podprep.py build "some-file.mp3" --engine offline
.\.venv\Scripts\python.exe podprep.py push --pending
.\.venv\Scripts\python.exe podprep.py watch connect 192.168.1.100:5555
.\.venv\Scripts\python.exe podprep.py watch install
```

## Privacy and compliance

- **No keys or cookies included**: the repository only ships `config.example.json` as a template; you fill in keys, cookies, proxies, and the watch IP locally
- **Data stays local**: library, cache, and sync state live on your computer; the watch app is fully offline
- **Never upload**: `config.json`, `yt_cookies*.txt`, `yt_chrome_profile/`, `pushed.json`, `pending_deletes.json`, `library.json`, `episodes/`, `downloads/`, or signing files (`*.keystore` / `*.jks`)
- **Copyright**: only download or process content you have the right to save, for personal study; do not redistribute copyrighted videos or subtitles
- **Platform terms**: YouTube, Bilibili, and other sites have their own terms of service; some content requires login cookies. Follow their rules and do not bypass paywalls or DRM

## Known limitations

- Works on Android 8+ smartwatches; fully adapted and tested for the Huawei Watch 3 466×466 round screen and rotating crown. Other Android watches can install and run the app, but different screen shapes/sizes and crown events may need minor adaptation
- The desktop app is currently Windows-only (PowerShell installer + `耳读.bat`); macOS/Linux users need to handle dependencies and adb themselves
- YouTube usually requires a proxy in mainland China; some content also needs login cookies or Node.js
- The watch release build currently uses the debug signing config; configure your own signing before distributing builds
- No mobile phone app or iOS app yet
- The desktop and watch UIs are currently in Chinese

## Acknowledgements

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / Whisper
- [Helsinki-NLP opus-mt-en-zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh)
- Qwen-ASR and OpenAI-compatible model providers
- PySide6, FFmpeg, Android platform-tools

## License

[MIT](LICENSE)
