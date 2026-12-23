---
name: ipod-music-prep
description: 把网易云音乐下载的 .ncm 文件，或 .mp3 与同名 .lrc 配对文件，转码并整理成 iPod nano 5（16GB）能正确播放、正确显示标题/艺人/专辑/封面/歌词的 MP3，输出到指定目录并按专辑归档。当用户提到 .ncm 转 mp3、给 iPod 导歌/整理曲库、iPod 上中文乱码、封面不显示、歌词不显示、批量写 mp3 标签、按专辑归档音乐时使用本技能。
---

# iPod 音乐预处理

## 用途

把散装的网易云音源（`.ncm`、或 `.mp3` + 同名 `.lrc`）统一成 iPod nano 5 可直接同步的 MP3：
音频参数合规、ID3v2.3 标签齐全、封面为 front cover、歌词内嵌为 USLT、按专辑归档并出校验报告。

iPod 只读内嵌元数据：外挂 `.lrc` 不会被读取，封面帧类型不对则不显示，ID3v2.4 + UTF-8 的中文常乱码。
这三件事是本技能存在的理由，处理时不要绕过。

## 何时使用

- 用户提供 `.ncm`，要求"转成 mp3 放进 iPod"
- 用户提供 `mp3 + lrc` 配对文件，要求"歌词在 iPod 上能显示"
- 用户要求批量整理/补全 mp3 的标题、艺人、专辑、封面、音轨号
- 用户抱怨 iPod 上某首歌乱码、没封面、没歌词、顺序乱
- 用户要求按专辑归档到某个目录（如 `D:\Music\iPod`）

## 快速开始

脚本：`scripts/ipod_nano_prep.py`（单文件，依赖 `mutagen` 与 `ffmpeg`，`ncmdump.exe` 可放在 `scripts/vendor/` 或仓库 `ncmdump/` 目录）

```powershell
$PY = ".\.python\python.exe"   # 工作区独立解释器，已内置 mutagen / zhconv / openpyxl / PyYAML / pythonnet / psutil
$S  = ".\.agents\skills\ipod-music-prep\scripts\ipod_nano_prep.py"

# 1) 先空跑，确认要处理的曲目与落点（不写文件、不联网）
& $PY $S "D:\Music\Inbox" -o "D:\Music\iPod" --dry-run

# 2) 正式处理整批（含 .ncm 与 mp3+lrc，自动回溯 .ncm 源目录找歌词与封面）
#    如需兼容存量库「艺人 - 曲名.mp3」命名，加 --name-style artist-title
& $PY $S "D:\Music\Inbox" -o "D:\Music\iPod"

# 3) 单张专辑：显式指定专辑名并重排音轨号
& $PY $S "D:\Music\Battle Studies" -o "D:\Music\iPod" --album "Battle Studies" --album-artist "John Mayer" --renumber

# 4) 体检已有曲库（只读并发，不改文件，检查 ID3v2.3 / APIC / 封面尺寸 / 歌词脏行 / 音质）
& $PY $S --verify-only "D:\Music\iPod" --report "D:\Music\audit.csv"

# 5) 修已有曲库的封面帧（type≠3 或超 600px/400KB；只改标签并自动校验音频区 MD5）
& $PY $S --fix-cover "D:\Music\iPod"
```

额外常用开关：
- `--name-style artist-title`：输出 `艺人 - 曲名.mp3`（默认 `track-title` 输出 `NN - 曲名.mp3`）
- `--lrc-dir "D:\Music\CloudMusic\MP3"`：追加外部歌词搜索目录（可重复指定）
- `--lyrics-placeholder "纯音乐，请欣赏"`：无歌词/纯音乐（缺外部 `.lrc` 且无内嵌歌词，或 `.lrc` 清洗后为空）时默认写入的占位文本（传 `""` 关闭）
- `--no-preview-check`：关闭 iTunes 官方时长试听片段检测（`--no-online` 会自动关闭）

`python` 不在 PATH 时用上面的托管解释器全路径；再找不到就 `where python` / `py -3` 试一次，别去装新环境。

## 处理流程

1. **解码**：若输入含 `.ncm`，按目录分组调用 `ncmdump.exe -d <目录> -o <输出>/_解码中`，得到 mp3/flac；跑完自动清理 `_解码中`。
2. **读源**：`ffprobe` 取时长/采样率/声道/码率，`mutagen` 取标题/艺人/专辑/音轨/年份/流派/封面/内嵌歌词。
3. **补全**：封面优先级 = 内嵌 APIC → 同目录 `cover/folder/front/album` 图或唯一一张图 → iTunes 搜索接口（`--no-online` 可关）。歌词优先级 = 同名 `.lrc` → 已内嵌 USLT → 默认纯音乐占位 `纯音乐，请欣赏`（`--lyrics-placeholder ""` 或 `--no-lyrics` 可关）。
4. **转码**：源已是合规 mp3（≤320 kbps、44.1/48 kHz、≤2 声道）就**直接复用不重编码**，只重写标签；否则 `libmp3lame` 重编码（默认 256k CBR，`--bitrate 320k` 可调，`--force-transcode` 强制重编）。
5. **写标签 + 校验 + 归档**：清空旧帧后按统一规则重写 ID3v2.3，逐首复读校验，落盘到 `<输出>/<专辑>/`，出 CSV 报告。

## 输出约定

```
<输出根目录>/
├─ <专辑名>/                     专辑名为空时落 未分类/
│  ├─ 01 - 曲名.mp3
│  ├─ 02 - 曲名.mp3
│  └─ ...
├─ _需处理/                      校验未通过的（封面/歌词/时长异常），不要同步进 iPod
│  └─ 曲名.mp3
└─ _处理报告_20261202-1730.csv
```

- **文件名** `NN - 曲名.mp3`：`NN` 取源 `TRCK` → 文件名前缀 → 同专辑顺序号；非法字符 `\ / : * ? " < > |` 替成 `_`，长度截到 70 字符；同名冲突加 ` (2)`。
- **已存在默认跳过**（可重复运行不重复干活），`--overwrite` 覆盖。
- **报告字段**：状态、处理方式（复用/转码 256k）、标题、艺人、专辑、音轨、时长、封面、歌词、输出路径、源文件、备注。
- 出现 `_需处理/` 时，把该目录与备注列一起报给用户，由其决定重下还是忽略。

## 决策规则

- **整批同专辑**（现场录音、合辑、拆分 CD）→ 必加 `--album` + `--renumber`，否则会按各自标签散成多个专辑目录。
- **多艺人合辑**（一张碟里每首艺人不同）→ 加 `--compilation`，脚本写 `TPE2=Various Artists` + `TCMP=1`，否则 iPod 会把同一张专辑拆成好几张。
- **只想补标签、不重编码** → 直接跑，脚本对合规 mp3 自动走"复用"。
- **用户明确要小体积** → `--bitrate 192k`；**要尽量保真** → `--bitrate 320k`。
- **用户要求平铺**（不分专辑目录）→ `--flat`。
- **繁体标签**：默认繁转简（`zhconv`）；用户要保留繁体加 `--no-simplify`。
- **不要为了"整齐"改专辑名或艺人名**：除 `--album` 显式指定外，一律尊重源标签。

## 交付时要说清楚

1. 完成/跳过/需处理/失败各多少首，封面与歌词的覆盖数
2. 输出根目录的绝对路径，以及报告 CSV 路径
3. 若用了 `--album` / `--renumber`，说明音轨号是重排的
4. 下一步：用 `iOpenPod.exe` 手动同步，或通过 `scripts/iopenpod_sync.py`（先 `--dry-run`，显式确认 + 二次复读后写入）同步，**同步前核对 Sync 面板右上角 Net 数值**（正常应是新增体积；若显示等于整库大小，说明判重失效，不要点 Sync）
5. 若跑过 `--verify-only`，把"合规 n / 总数"与主要问题类型一并说明

## 常见故障

| 现象 | 处理 |
|---|---|
| `未找到 ffmpeg` | 装 ffmpeg 或用 `--ffmpeg <path>`；脚本会自动搜 WinGet 包目录 |
| `未找到 ncmdump.exe` | 确认 `scripts/vendor/ncmdump.exe` 在，或用 `--ncmdump <path>` |
| 中文乱码 | 检查是否走了 ID3v2.4；脚本固定写 2.3 + UTF-16，勿手改成 2.4 |
| 封面不显示 | 用 `--verify-only` 看是否"封面帧不是 front cover"，再用 `--fix-cover` 修 |
| 歌词不显示 | 确认 `.lrc` 与 mp3 同名同目录（或 `lyrics/` 子目录），再用 `--verify-only` 看 USLT 是否存在 |
| 时长对不上/疑似试听片段 | 报告备注会写源时长；30–60 秒的多半是试听，重下 |
| `_需处理/` 里出现文件 | 看备注：缺封面/歌词不算阻断，时长异常才是 |

设备参数、字节级细节与排查矩阵见 `references/ipod-nano-5-spec.md`。

## 不要做的事

- 不要用 `ffmpeg -map_metadata 0` 直接搬标签：会把 `TSSE=Lavf…` 和 2.4 版本一起带进来，中文易乱码。
- 不要写 ID3v2.4，也不要用 UTF-8 编码文本帧。
- 不要把封面写成 `APIC type=0`（OTHER），iPod/iTunes 只认 `type=3`。
- 不要把 `.lrc` 拷到输出目录当作歌词交付，iPod 不读外部歌词。
- 不要直接改 iPod 上的 `iPod_Control` 数据库；同步只走 iOpenPod。
