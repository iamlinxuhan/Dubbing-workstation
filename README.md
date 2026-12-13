# 配音工作台

这是一个使用 PySide6 构建的跨平台桌面配音工具，适用于 Windows、macOS 和 Linux。

## 运行

需要 Python 3.10 或更新版本。源码运行时需要系统安装 FFmpeg，或将其路径设为 `FFMPEG_PATH`。

```bash
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# Windows PowerShell
# .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

Windows 打包版随包包含 LGPL 构建的 FFmpeg，无需用户另外安装。源码运行时可将 FFmpeg 放入 `PATH`，或通过 `FFMPEG_PATH` 指定可执行文件路径。

## 构建可执行文件

请在目标操作系统上构建（例如 Windows `.exe` 应在 Windows 上构建）：

```bash
python -m pip install -r requirements.txt
python -m pip install -r requirements-build.txt
python -m PyInstaller --clean DubbingStudio.spec
```

GitHub Actions 会从 FFmpeg-Builds 下载 Windows x64 的 LGPL 静态版 FFmpeg，校验其许可类型后放入 `vendor/ffmpeg/`，再由 `DubbingStudio.spec` 打入单文件程序。首次运行时 PyInstaller 会将 FFmpeg 解压到临时目录，程序自动调用该副本。每次构建都会同时发布第三方许可说明。

推送到 `main` 后，GitHub Actions 会自动测试并构建 Windows EXE；可从该次 Actions 运行的 Artifacts 下载程序及许可说明。

## 功能

- 导入视频及完全消音、留音效、原声版本。
- 导入 SRT/VTT 字幕，或粘贴简单台词、精确时间码台词。
- 台本可选；无台本时可自由录音，有台本时可编辑角色和时间并按组逐句或整段录音。
- 试听、管理录音，或将独立录音另存为 WAV；不必先合成视频。
- 使用 FFmpeg 保留视频画面，并将各句配音与视频音轨混合导出为 MP4。
- 本地保存项目设置和录音；视频和录音不会上传。

项目设置和录音保存到当前操作系统的应用数据目录。视频仅记录本机文件路径，因此移动或删除源视频后需要重新选择文件。

旧 HTML 版保存在浏览器里的项目设置和录音与桌面版彼此隔离，不会自动迁移；需要在新工作台重新导入台本和视频。
