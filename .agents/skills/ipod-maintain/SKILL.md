---
name: ipod-maintain
description: 维护和排查已有 iPod nano 5 MP3 曲库：只读复核合规性、原位无损修复封面帧（type=3 与 600px JPEG，内置音频区 MD5 校验）、跨目录清洗并补写网易云 .lrc 歌词、按需做逐帧深度体检或导出 Excel 报告、排查乱码/封面/歌词故障以及运行全量回归测试。当用户要求检查曲库、补歌词、修封面、排查播放显示问题或验证工具链健康时使用本技能。
---

# iPod 曲库维护、排障与回归测试

## 工具分层与默认选择

1. **日常首选**
   - `scripts/ipod_nano_prep.py --verify-only`：并发只读复核（真 MP3、ID3v2.3、`APIC type=3`、封面尺寸、歌词脏行、码率）。
   - `scripts/ipod_nano_prep.py --fix-cover`：原位无损修封面帧与尺寸，自动校验跳过 ID3 头部后的音频区 MD5。
   - `scripts/embed_lyrics.py`：跨目录匹配外部 `.lrc`，清洗网易云 JSON 与制作人行后写入 `USLT`（默认自动校验音频区 MD5）。
2. **按需显式调用（平时不主动触发）**
   - `scripts/audit_library.py` + `scripts/gen_audit_report.py`：**仅当用户明确要求**“深度逐帧体检”或“导出 CSV/Excel 体检报告”时才调用。
   - `lrc2uslt.py`：**仅作非网易云标准同目录同名 `.lrc` 兜底**（不会清洗网易云 JSON 脏行，网易云来源严禁使用）。
3. **工具链自检**
   - `tests/test_toolchain.py` + `tests/test_iopenpod_sync.py`（共 18 项，全在临时目录运行，零污染）。

## 常用命令（PowerShell）

```powershell
$PY = ".\.python\python.exe"

# 1) 并发只读复核（不改任何文件）
& $PY .\scripts\ipod_nano_prep.py --verify-only "<曲库目录>"

# 2) 原位无损修封面（自动校验音频区 MD5）
& $PY .\scripts\ipod_nano_prep.py --fix-cover "<曲库目录>"

# 3) 跨目录补歌词（先 dry-run，默认读取 .env 中的 IPOD_STAGING_DIR 与 IPOD_LRC_DIRS）
& $PY .\scripts\embed_lyrics.py --music "<曲库目录>" --dry-run
& $PY .\scripts\embed_lyrics.py --music "<曲库目录>" --write-placeholder
# 额外歌词目录可重复传 --lrc-dir "<目录>"

# 4) 仅在用户明确要求深度体检/Excel 时使用：
& $PY .\scripts\audit_library.py --root "<曲库目录>" --report "<输出.csv>"
& $PY .\scripts\gen_audit_report.py --src "<输出.csv>" --out "<输出.xlsx>" --scope "<曲库目录>"

# 5) 仅非网易云标准同目录 .lrc 兜底：
& $PY .\lrc2uslt.py "<目录>" --dry-run
& $PY .\lrc2uslt.py "<目录>" --keep

# 6) 工具链回归测试（18 项）
& $PY -m unittest discover -s ".\tests" -v
```

## 常见故障速查

| 现象 | 原因 | 处置 |
|---|---|---|
| iPod 歌名/歌手乱码或空白 | ID3v2.4 + UTF-8 | 用 `ipod_nano_prep.py` 重写为 ID3v2.3 + UTF-16 |
| 电脑有封面，iPod 不显示或划动卡顿 | `APIC type≠3`、PNG 或超 600px/400KB | 先 `--verify-only` 定位，再 `--fix-cover` 无损修复 |
| 歌词空白或满屏 JSON/时间轴 | 外挂 `.lrc` 未内嵌，或未洗网易云 JSON | 用 `embed_lyrics.py`（先 `--dry-run`）清洗重写 `USLT` |
| 文件名冒号/问号变 `_` | Windows 非法字符限制 | 正常现象，iPod 显示内部 ID3 标签，不要批量回改 |
| Excel 生成报 `PermissionError` | 目标 `.xlsx` 正被占用 | 传备用 `--out` 或设 `$env:AUDIT_OUT="<备用路径>"` |

详细字节级排查矩阵见 `.agents/skills/ipod-router/references/ipod-nano-5-spec.md`。

## 规则与交付偏好

- 批量修改前先跑 `--verify-only` 或 `--dry-run`；不得绕过音频区 MD5 校验（不要轻易加 `--no-verify-md5`）。
- 删除或重命名文件前必须先征得用户同意；本机回收站需用 Python `ctypes` 调 `shell32.SHFileOperationW`。
- 平时直接在对话里简洁汇报结果（合规 n/总数、修复数、补歌词数、主要问题类型），**不主动生成 CSV/Excel 报告文件**。
