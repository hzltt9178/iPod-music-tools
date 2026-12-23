---
name: ipod-import
description: 将网易云下载的 .ncm 或散装 .mp3/.flac/.m4a/.wav + .lrc 转码或无损复用，整理成 iPod nano 5 可直接播放、无乱码、带正面封面（APIC type=3）与内嵌歌词（USLT）的 ID3v2.3 MP3。当用户提到 .ncm 转 mp3、新歌入库、整理整张专辑、处理多艺人合辑、平铺输出、按艺人-曲名命名、繁转简或试听片段检测时使用本技能。
---

# iPod 新歌预处理与入库

## 核心脚本与环境

- 主脚本：`scripts/ipod_nano_prep.py`
- 解释器：`.\.python\python.exe`（或 `.\py.cmd`）
- 外部依赖：`ffmpeg` / `ffprobe`（PATH 或 `.env` 中 `IPOD_FFMPEG` / `IPOD_FFPROBE`），处理 `.ncm` 需 `ncmdump.exe`（`.\ncmdump\ncmdump.exe` 或 `IPOD_NCMDUMP`）
- 硬件规格与编码红线见 `.agents/skills/ipod-router/references/ipod-nano-5-spec.md`

## 标准执行步骤

1. **先确认目录与命名偏好**  
   未显式传入输出目录或外部歌词目录时，优先读取 `.env` 中的 `IPOD_LIBRARY_DIR` / `IPOD_LRC_DIRS`。
2. **先空跑预览（必做）**  
   ```powershell
   $PY = ".\.python\python.exe"
   $S  = ".\scripts\ipod_nano_prep.py"

   & $PY $S "<输入目录>" -o "<输出目录>" --dry-run
   ```
   若用户要求平铺并沿用 `艺人 - 曲名.mp3` 命名，追加 `--flat --name-style artist-title`；有外部歌词目录可重复传 `--lrc-dir "<目录>"`。
3. **向用户确认预览无误后正式执行**  
   ```powershell
   # 平铺入库（兼容存量「艺人 - 曲名.mp3」命名）
   & $PY $S "<输入目录>" -o "<输出目录>" --flat --name-style artist-title --lrc-dir "<歌词目录>"

   # 按专辑分目录（默认 track-title，即 NN - 曲名.mp3）
   & $PY $S "<输入目录>" -o "<输出目录>"
   ```

## 场景参数决策

- **整批同一张专辑 / 现场录音**：必加 `--album "<专辑名>" --renumber`（可配 `--album-artist "<艺人名>"`、`--track-start N`）。
- **多艺人合辑（防在 iPod 里拆成多张专辑）**：加 `--album "<专辑名>" --compilation --renumber`（自动写 `TPE2=Various Artists` + `TCMP=1`）。
- **只想补标签、不重编码**：直接跑，合规 MP3（≤320 kbps、44.1/48 kHz、≤2 声道）会自动走无损复用。
- **体积与音质偏好**：默认 `256k` CBR；要省空间用 `--bitrate 192k`，要更高码率用 `--bitrate 320k`，确需强制重编才加 `--force-transcode`。
- **繁简标签**：默认 `zhconv` 繁转简；用户明确要保留繁体加 `--no-simplify`。
- **离线 / 试听检测**：`--no-online` 关闭联网搜封面与试听检测；仅关试听检测用 `--no-preview-check`。
- **歌词占位词**：无歌词/纯音乐（缺外部 `.lrc` 且无内嵌 `USLT`，或 `.lrc` 清洗后为空）默认写 `纯音乐，请欣赏`（`--lyrics-placeholder ""` 或 `--no-lyrics` 可关闭）。
- **覆盖策略**：已存在同名输出默认安全跳过；仅在用户明确要求时加 `--overwrite`。

## `_需处理/` 与交付汇报

- 脚本会以 iTunes `trackTimeMillis`（查 `tw/hk/jp/us` 区）检测不完整试听片段；本地时长 `< 官方 - max(12s, 官方*12%)` 会被隔离进 `<输出目录>/_需处理/`。查不到官方时长直接放行。
- 完成后直接在对话里简洁汇报：**完成/跳过/需处理/失败数量、封面与歌词覆盖数、输出目录、`_需处理/` 列表与原因**；若用了 `--album` / `--renumber`，提醒音轨号已重排。
- 不要主动生成 CSV/Excel 体检报告文件（仅在用户明确要求时传 `--report`）。

## 红线

- 不擅自改动原始歌名、艺人名或专辑名（除 `--album` / `--album-artist` / `--compilation` 显式指定外）。
- 不把外挂 `.lrc` 当作歌词交付；iPod 只读内嵌 `USLT`。
- 禁止用 `ffmpeg -map_metadata 0` 搬运标签；禁止写 ID3v2.4 / UTF-8 / `APIC type=0`。
- 若用户随后要求同步到 iPod，转交 `ipod-sync`（先 `--dry-run`）。
