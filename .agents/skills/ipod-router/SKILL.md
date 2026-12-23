---
name: ipod-router
description: iPod nano 5 音乐工具集总控路由器。当用户提出跨阶段/复合需求（如“把新歌处理入库、按歌单更新 m3u8 再同步到 iPod”）、需求边界模糊、或不确定该用哪个工具时使用本技能；自动识别意图并按「ipod-import → ipod-maintain → ipod-playlist → ipod-sync」顺序分步串联调用对应子技能，每次跨入写操作或同步前停下来展示预览并等用户确认。
---

# iPod 工具集总控路由

## 职责与协作模式

本工作区采用 **1 总控 + 4 场景子技能** 的混合模式：

- **单场景直达**：4 个子技能各自保留精准触发描述，明确单一需求可直接命中对应子技能。
- **总控编排**：遇到复合任务、跨阶段流水线或模糊提问时，由 `ipod-router` 负责分类、拆解阶段，并按固定安全顺序串联调用。

设备硬件限制、ID3 字节级规范与排查矩阵见本技能附带的 [ipod-nano-5-spec.md](references/ipod-nano-5-spec.md)。

## 路由表

| 用户意图 / 关键词 | 目标子技能 | 底层主脚本 |
|---|---|---|
| `.ncm` 转 mp3、新歌/专辑/合辑入库、转码、繁转简、试听片段检查 | `ipod-import` | `scripts/ipod_nano_prep.py` |
| 曲库只读复核、补歌词、修封面、乱码/没封面/没歌词排障、深度逐帧体检/Excel、跑回归测试 | `ipod-maintain` | `scripts/ipod_nano_prep.py`、`scripts/embed_lyrics.py`（按需：`audit_library.py` / `gen_audit_report.py` / `lrc2uslt.py`） |
| 按网易云歌单排序、生成 `.m3u8`、改名加序号前缀、排除曲目清单 | `ipod-playlist` | `scripts/netease_order.py` + `scripts/_exclusions.py` |
| 同步到 iPod、iOpenPod `--probe`/`--dry-run`、核对 `Net` 与变更分组、同步异常接管或回滚 | `ipod-sync` | `scripts/iopenpod_sync.py` + `iOpenPod\iOpenPod.exe` |

## 多阶段串联规则

复合需求严格按以下顺序分阶段执行：

`ipod-import` → `ipod-maintain` → `ipod-playlist` → `ipod-sync`

**强制停顿点（确认闸门）**：
1. 进入任意**写文件 / 改标签 / 重命名**阶段前，先跑 `--dry-run` 或 `--verify-only` 并展示预览结果，等用户确认。
2. 跨入 `ipod-playlist --apply-rename` 前，必须先展示 `改名计划.csv` 并取得用户明确同意。
3. 跨入 `ipod-sync` 正式写入前，必须先跑 `--dry-run` 展示 `3  Review` 摘要，且最终确认词与 TOCTOU 二次复读均由 `scripts/iopenpod_sync.py` 强制校验。
4. 若上一阶段出现 `_需处理/`、未匹配曲目、风险告警或非零退出码，先停下说明原因并交由用户决策，不盲目推进下一阶段。

## 共享环境与红线

- **Python 解释器**：`.\.python\python.exe`（或 `.\py.cmd`，Python 3.13，已预装 `mutagen`、`zhconv`、`openpyxl`、`PyYAML`、`pythonnet`、`psutil`），不要重装环境。
- **外部工具**：`ffmpeg`、`ffprobe`、`fpcalc`（PATH 或 `.env`）；`ncmdump.exe`（`.\ncmdump\ncmdump.exe`）；`iOpenPod.exe`（`.\iOpenPod\iOpenPod.exe`）。
- **路径配置**：用户未显式传入目录时，优先读取根目录 `.env`（`IPOD_LIBRARY_DIR`、`IPOD_STAGING_DIR`、`IPOD_LRC_DIRS`、`IPOD_EXCLUDED_FILE`、`IPOD_OPENPOD_EXE`、`IPOD_EXPECTED_M3U8`）。
- **五条红线**：
  1. 一律写 **ID3v2.3 + UTF-16**、`USLT encoding=1`、`APIC type=3`（front cover）；禁止 ID3v2.4 / UTF-8 / `APIC type=0` / `ffmpeg -map_metadata 0`。
  2. 只动标签的批量操作必须校验跳过 ID3 头部后的音频区 MD5 不变。
  3. 绝不直接读写 iPod 的 `iPod_Control` / `iTunesDB`；同步只能走 `iOpenPod.exe`（手动或经 `scripts/iopenpod_sync.py` 确认与二次复读后）。
  4. 严禁删除或覆盖本地 `ipod_db_backup_*/` 备份快照。
  5. **交付偏好**：平时处理完歌曲直接在对话里简洁汇报结果（数量、封面/歌词覆盖、异常项），**不主动生成 CSV/Excel 体检报告文件**（仅在用户明确要求时生成）。
