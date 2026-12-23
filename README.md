# iPod 音乐预处理与同步工具集（网易云 → iPod nano 5）

面向 **iPod nano 5（16GB）** 的 Windows 本地音乐预处理与半自动同步工具链：把网易云音乐 `.ncm` 或散装 `.mp3/.flac/.m4a/.wav` + `.lrc` 整理为 iPod 可直接播放、无乱码、带正面封面（`APIC type=3`）和内嵌歌词（`USLT`）的 ID3v2.3 MP3，并配合 `iOpenPod` 安全写入设备。

## 核心能力

- **全流程预处理**（`.agents/skills/ipod-music-prep/scripts/ipod_nano_prep.py`）：`.ncm` 自动解密与原目录回溯、合规 MP3 无损复用、ID3v2.3 + UTF-16 全量重写、繁转简、600px JPEG 封面归一化、网易云 JSON/QRC 歌词清洗、iTunes 官方时长试听片段检测、`--verify-only` 并发体检、`--fix-cover` 无损修封面（内置音频区 MD5 校验）。
- **iOpenPod 半自动同步引导**（`scripts/iopenpod_sync.py` + `scripts/_exclusions.py`）：基于 Windows UI Automation 的单目录一次对齐辅助脚本，前置校验设备、工具、`.m3u8` 与排除曲目，汇总 `3  Review` 的容量/分组/歌单变更并在**显式确认 + TOCTOU 二次复读**一致后触发写入；异常时熔断并输出三段中文人工接管指引。
- **辅助脚本**（`scripts/`）：
  - `embed_lyrics.py`：跨目录匹配 `.lrc` 写入 `USLT`（默认音频区 MD5 校验）
  - `netease_order.py`：按网易云歌单顺序生成 `.m3u8` / 改名计划（支持 `--exclude-file` / `IPOD_EXCLUDED_FILE`）
  - `audit_library.py` / `gen_audit_report.py`：逐帧深度体检与三表 Excel 报告
  - `_env.py` / `_exclusions.py`：零第三方依赖的 `.env` 加载与排除曲目归一化模块

## 快速开始

1. 复制 `.env.example` 为 `.env` 并填写本机曲库与歌词目录（`.env` 已被 `.gitignore` 忽略）。
2. 准备本地外部依赖：`ffmpeg` / `ffprobe` / `fpcalc`（PATH 或 `.env`），以及 `ncmdump/ncmdump.exe` 与 `iOpenPod/iOpenPod.exe`（本地放置，不入库）。
3. 使用 Python 3.13（推荐工作区独立环境 `.\.python\python.exe`，依赖 `mutagen`、`zhconv`、`openpyxl`、`PyYAML`、`pythonnet`、`psutil`）：

```powershell
$PY = ".\.python\python.exe"
$S  = ".\.agents\skills\ipod-music-prep\scripts\ipod_nano_prep.py"

# 1) 空跑预览与正式预处理
& $PY $S "D:\Music\Inbox" -o "D:\Music\iPod" --flat --name-style artist-title --dry-run
& $PY $S "D:\Music\Inbox" -o "D:\Music\iPod" --flat --name-style artist-title

# 2) 只读体检与无损修封面
& $PY $S --verify-only "D:\Music\iPod"
& $PY $S --fix-cover "D:\Music\iPod"

# 3) iOpenPod 半自动同步（先 --probe / --dry-run，确认无误再正式运行）
& $PY .\scripts\iopenpod_sync.py --probe
& $PY .\scripts\iopenpod_sync.py --dry-run
& $PY .\scripts\iopenpod_sync.py

# 4) 运行全量自动化测试（18 项，临时目录运行，不碰真实曲库与设备）
& $PY -m unittest discover -s ".\tests" -v
```

## 安全底线

- 绝不直接读写 iPod 盘符下的 `iPod_Control` / `iTunesDB`；同步仅通过 `iOpenPod.exe`（手动或经 `scripts/iopenpod_sync.py` 确认与二次复读后）完成。
- 同步前务必核对 `3  Review` 中的 `Net` 数值与变更分组；本地 `ipod_db_backup_*/` 备份目录严禁删除或覆盖。

## 详细文档

- 大白话全功能教程：[docs/工具集使用指南.md](docs/工具集使用指南.md)
- 简洁速查：[使用说明.txt](使用说明.txt)
- 工作区规则与 AI 约定：[AGENTS.md](AGENTS.md)
- iOpenPod 半自动同步设计文档：[docs/designs/iopenpod_sync_automation.md](docs/designs/iopenpod_sync_automation.md)
