<div align="center">

# iPod 音乐预处理与同步工具集

![Platform Windows](https://img.shields.io/badge/Platform-Windows-0078D6)
![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Target Classic iPod](https://img.shields.io/badge/Target-Classic%20iPod-555555?logo=apple&logoColor=white)
[![License MIT](https://img.shields.io/badge/License-MIT-green)](./LICENSE)

<p>
  <b>简体中文</b> · <a href="./README.en.md">English</a> &nbsp;|&nbsp;
  <a href="./docs/工具集使用指南.md">完整使用指南</a> ·
  <a href="./使用说明.txt">速查手册</a> ·
  <a href="./CHANGELOG.md">更新日志</a> ·
  <a href="https://github.com/hzltt9178/iPod-music-tools/issues">问题反馈</a>
</p>

<p>
  给 <b>经典 iPod</b>（已在 iPod nano 5 和 nano 7 上实测，因为作者手里只有这两款机型）用的 Windows 本地整理与同步工具。<br>
  把网易云下载的 <code>.ncm</code> 和散装音频/歌词，收拾成插上就能播、不乱码、带封面、带内嵌歌词的 MP3，再配合 <code>iOpenPod</code> 安全写进设备。
</p>

</div>

---

| 分类 | 内容导航 |
| :--- | :--- |
| **先看懂** | [能干什么](#features) · [支持格式与输出规格](#formats) |
| **装起来用** | [环境要求](#requirements) · [准备与配置](#setup) · [日常怎么用](#usage) |
| **安全与排错** | [红线与清理](#safety-cleanup) · [常见问题](#faq) · [目录结构与测试](#dev) |

<a id="features"></a>
## 能干什么

| | 功能 | 大白话说明 |
| :---: | :--- | :--- |
| 🎵 | **解密与不伤音质复用** | 自动调 `ncmdump` 解密 `.ncm`，并回原文件夹翻出同名 `.lrc` 和封面图。本身已经合规的 MP3 直接复用音频，不二次有损压制。 |
| 🖼️ | **修乱码与封面** | 全部重写为经典 iPod 稳认的 `ID3v2.3 + UTF-16`，默认繁体转简体；封面统一压成 ≤600×600 JPEG（<400 KB）并标成 `APIC type=3`（正面封面）。 |
| 📝 | **洗歌词并塞进 MP3** | 去掉网易云 JSON/QRC 乱码行和“作词/编曲”等制作人信息，写进 MP3 内嵌 `USLT`（iPod 不看外面的 `.lrc`）。没有外部 `.lrc` 且无内嵌歌词（或清洗后无正文）的曲目，默认写入占位句 `纯音乐，请欣赏`（传 `--lyrics-placeholder ""` 可关闭）。 |
| 🔍 | **揪试听片段 + 无损体检** | 对比 iTunes 官方时长，把 30 秒试听残缺版隔离进 `_需处理\`；支持 `--verify-only` 快速体检和 `--fix-cover` 原位修封面（自动核对音频区 MD5，不动声音数据）。 |
| 📋 | **按网易云歌单排顺序** | `netease_order.py` 按网易云歌单清单生成 `.m3u8` 或改名计划，支持用 `--exclude-file` 过滤掉永久不要的歌。 |
| 🔄 | **iOpenPod 半自动同步** | `iopenpod_sync.py` 通过 Windows UI Automation 把 `iOpenPod.exe` 推进到 `3  Review`，列出容量和增删变化；等你敲完确认口令、二次复读完全一致才点写入，不对劲立刻停下并教你手动怎么点。 |
| 🤖 | **5 个场景化 AI Skill** | `.agents/skills/` 提供 `ipod-router`（总控）+ `ipod-import` / `ipod-maintain` / `ipod-playlist` / `ipod-sync` 四个子技能；在支持 Skill 的 AI 助手里直接用大白话吩咐，就能按安全顺序分步执行。 |

<a id="formats"></a>
## 支持格式与输出规格

| 输入格式 | 怎么处理 | 是否重编码 | 需要什么工具 |
| :--- | :--- | :---: | :--- |
| `.ncm` | 先解密成原始音频，再按对应音频规则处理 | 看解密出来的格式 | `ncmdump.exe` + `ffmpeg` |
| `.mp3` | 采样率 32/44.1/48 kHz 且码率 ≤320 kbps 直接复用；否则重编码 | 默认复用（加 `--force-transcode` 可强制重编） | `ffmpeg` / `ffprobe` |
| `.flac` / `.m4a` / `.wav` | 转成 CBR MP3（默认 `256k`，可用 `--bitrate` 改） | ✅ | `ffmpeg` / `ffprobe` |
| `.lrc` | 洗掉时间轴和网易云脏行，写进 MP3 的 `USLT` 帧 | — | 仅 Python（`mutagen`） |
| `.jpg` / `.jpeg` / `.png` | 自动抓内嵌图或目录封面，压成 ≤600px JPEG | — | `ffmpeg` |

> [!NOTE]
> **输出规格与兼容边界**：音频统一为 `libmp3lame` CBR（44.1/48 kHz，≤320 kbps，默认 256k）；标签 `ID3v2.3 + UTF-16`；封面 `APIC type=3`；歌词 `USLT` 纯文本（缺歌词默认写占位句 `纯音乐，请欣赏`）。默认按 `<输出目录>/<专辑>/<NN> - <曲名>.mp3` 放，加 `--flat --name-style artist-title` 可平铺成 `艺人 - 曲名.mp3`。  
> iPod classic / Video / nano / mini / shuffle 都能直接播（不支持封面或歌词的老机子会自动忽略）；iPod touch 可以用产出的 MP3，但不适用 `iOpenPod` 同步。

<a id="requirements"></a>
## 环境要求

| 组件 | 必需 / 按需 | 说明 |
| :--- | :---: | :--- |
| **Windows（64 位）** | 必需 | 整套脚本跑在 Windows 上；`iopenpod_sync.py` 需要系统自带的 `.NET Framework 4.x`（`WPF\UIAutomationClient.dll`）。 |
| **Python 3.13** | 必需 | 依赖 `mutagen`、`zhconv`、`openpyxl`、`PyYAML`、`pythonnet`、`psutil`（可放进仓库 `.\.python\` 独立运行）。 |
| **ffmpeg / ffprobe** | 必需 | 测音频参数、转码、缩封面。放进 `PATH` 或在 `.env` 里填路径都行。 |
| **ncmdump.exe** | 按需 | 只有要解 `.ncm` 时才需要（测试版本 v1.5.1，不入库）。 |
| **iOpenPod.exe + fpcalc** | 按需 | 同步进 iPod 时需要（`iopenpod_sync.py` 适配 `iOpenPod v2.1.4`，不入库）。 |

打开 PowerShell 跑一下这三条，能出版本号就说明基础环境齐了：

```powershell
python --version
ffmpeg -version | Select-Object -First 1
ffprobe -version | Select-Object -First 1
```

<a id="setup"></a>
## 准备与配置

### 1. 装 Python 依赖

如果仓库里已经放了独立运行时 `.\.python\python.exe`，直接用根目录的 `.\py.cmd` 就行；用系统 Python 的话先装包：

```powershell
python -m pip install mutagen zhconv openpyxl PyYAML pythonnet psutil
```

### 2. 把不入库的外部工具放对位置

`ncmdump`、`iOpenPod`、`.python` 都在 `.gitignore` 里，克隆完仓库需要自己放进去。注意**不要解压成双层同名文件夹**：

```text
iPod-music-tools/
├── .env                          # 下一步从 .env.example 复制
├── .python/python.exe            # 可选：独立 Python 运行时
├── ncmdump/ncmdump.exe           # 网易云 .ncm 解密工具
├── iOpenPod/iOpenPod.exe         # iPod 图形同步软件（v2.1.4）
└── scripts/
```

### 3. 复制 `.env` 填本机路径

`.env` 已被 `.gitignore` 忽略，不会不小心提交到 Git：

```powershell
Copy-Item .env.example .env
```

打开 `.env` 改好自己的真实目录：
- `IPOD_LIBRARY_DIR`：给 `iOpenPod` 同步用的主曲库目录
- `IPOD_STAGING_DIR`：待导入或体检的默认目录
- `IPOD_LRC_DIRS`：外部 `.lrc` 歌词目录（多个用分号 `;` 隔开）
- `IPOD_OPENPOD_EXE` / `IPOD_EXPECTED_M3U8` / `IPOD_EXCLUDED_FILE`：可选，给 `iopenpod_sync.py` 和歌单排除用

<a id="usage"></a>
## 日常怎么用

在仓库根目录打开 PowerShell，先设两个快捷变量（用系统 Python 就把 `$PY` 改成 `"python"`）：

```powershell
$PY = ".\.python\python.exe"
$PREP = ".\scripts\ipod_nano_prep.py"
```

### 1. 处理新歌（先空跑看一眼，再正式跑）

```powershell
# 空跑预览：不写文件、不联网，先确认没问题
& $PY $PREP "D:\Music\Inbox" -o "D:\Music\iPod" --flat --name-style artist-title --dry-run

# 正式处理（去掉 --flat 就会按专辑建子文件夹）
& $PY $PREP "D:\Music\Inbox" -o "D:\Music\iPod" --flat --name-style artist-title

# 完全离线处理（不联网补封面，也不查 iTunes 官方时长）
& $PY $PREP "D:\Music\Inbox" -o "D:\Music\iPod" --no-online

# 不给缺歌词的曲目自动写“纯音乐，请欣赏”占位句
& $PY $PREP "D:\Music\Inbox" -o "D:\Music\iPod" --lyrics-placeholder ""
```

### 2. 体检、无损修封面、跨目录补歌词

```powershell
# 只读体检整个曲库，不动任何文件
& $PY $PREP --verify-only "D:\Music\iPod"

# 原位修封面（改成 front cover + 压到 ≤600px，自动校验音频区 MD5）
& $PY $PREP --fix-cover "D:\Music\iPod"

# 跨目录找 .lrc 补写歌词（先 --dry-run 看能配上几首）
& $PY .\scripts\embed_lyrics.py --music "D:\Music\iPod" --dry-run
& $PY .\scripts\embed_lyrics.py --music "D:\Music\iPod"
```

### 3. 按网易云歌单生成 `.m3u8`

```powershell
# 支持 txt / csv / tsv / json / m3u8 清单；可加 --exclude-file 过滤排除曲目
& $PY .\scripts\netease_order.py --order ".\playlist.txt" --music "D:\Music\iPod" --out "D:\Music\iPod" --name "main.m3u8"
```

### 4. 半自动同步到 iPod

插上 iPod 后按顺序跑这三步：

```powershell
# 1) 只读检查 iOpenPod 界面控件 ID 对不对得上
& $PY .\scripts\iopenpod_sync.py --probe

# 2) 空跑推进到 3 Review，看完变更摘要就退出，不点写入
& $PY .\scripts\iopenpod_sync.py --dry-run

# 3) 正式运行（核对摘要后按提示敲确认口令才触发写入）
& $PY .\scripts\iopenpod_sync.py
```

<a id="safety-cleanup"></a>
## 红线与清理

- **绝不直接改 iPod 数据库**：脚本不碰 iPod 盘符下的 `iPod_Control` / `iTunesDB`，写歌只走 `iOpenPod.exe`。
- **点写入前必看 `3  Review`**：确认 `Net` 容量变化和增删分组正常再放行；发现要重复灌整库立刻取消。
- **绝不删数据库备份**：本地 `ipod_db_backup_*/` 存着 iPod 数据库原始备份，千万别删也别覆盖。
- **卸载与清缓存**：
  - 不用时直接删掉本仓库目录就行（**删之前先把 `ipod_db_backup_*/` 挪到安全地方**）。
  - 封面和官方时长缓存放在 `%LOCALAPPDATA%\ipod_nano_prep\`，随时可以手动删，不影响曲库。

<a id="faq"></a>
## 常见问题

<details>
<summary><b>会不会把原文件改坏，或者把 MP3 二次压损音质？</b></summary>

不会。
- 预处理默认输出到新目录，不碰原始输入文件；目标目录已有同名文件时默认跳过，加 `--overwrite` 才会覆盖。
- 源 MP3 只要满足 `32/44.1/48 kHz` 且码率 `≤320 kbps`，默认直接复用音频流，只重写标签，不做二次有损重编码。
- `--fix-cover` 和 `embed_lyrics.py` 只改标签，改前后都会算一遍“跳过 ID3 头部后的音频区 MD5”，确保声音数据一字节没变。

</details>

<details>
<summary><b>脚本会联网吗？能不能彻底断网跑？</b></summary>

只有 `ipod_nano_prep.py` 会联网，且只访问 `https://itunes.apple.com/search`（按 `tw/hk/jp/us` 顺序查），结果缓存在 `%LOCALAPPDATA%\ipod_nano_prep\covers\`：
1. 本地没封面时搜 600px 专辑/单曲图；
2. 查官方完整时长（`trackTimeMillis`），揪出 30 秒试听片段。

加 `--no-online` 就会把这两项一起关掉，彻底离线运行；只想关试听检测、仍联网补封面就单加 `--no-preview-check`；`--dry-run` 默认也不联网。其他脚本全都是纯本地运行。

</details>

<details>
<summary><b>为什么 iPod 上中文乱码、封面不显示或歌词空白？</b></summary>

这是经典 iPod 的老固件限制：
- **乱码**：老 iPod 读 `ID3v2.4 + UTF-8` 经常出乱码，必须写成 `ID3v2.3 + UTF-16`。
- **封面不显示**：封面标成 `APIC type=0`（杂图）、用了 PNG 或图片太大时容易被忽略，要改成 `APIC type=3` + ≤600×600 JPEG。
- **歌词空白**：iPod 不读旁边放着的 `.lrc`，只认 MP3 内部的 `USLT` 纯文本歌词。

拿 `--verify-only` 扫一遍曲库，一眼就能看出缺哪项。

</details>

<details>
<summary><b>iopenpod_sync.py 中途停住了或报错怎么办？</b></summary>

脚本遇到异常会自动停手，不会乱点写入按钮，并打印三段中文指引（停在哪一步、为什么停、接下来自己在 iOpenPod 里怎么点）。如果升级了 `iOpenPod` 导致界面控件变了，先跑 `--probe` 测一下，不兼容就直接手点 `iOpenPod.exe` 同步。

</details>

<details>
<summary><b>iOpenPod 弹窗提示 “Install Missing Tools” 失败怎么办？</b></summary>

如果电脑里已经通过 WinGet 装好了 `ffmpeg` / `ffprobe` / `fpcalc`，弹窗报安装失败（常见 `exit -1978335189`）通常是检测缓存没刷新，直接关掉重开 `iOpenPod.exe` 就好，不用一直点安装。

</details>

<a id="dev"></a>
## 目录结构与测试

| 路径 | 干嘛的 |
| :--- | :--- |
| `scripts/ipod_nano_prep.py` | 主力预处理脚本（解码、转码/复用、ID3v2.3、封面归一化、歌词清洗、默认占位歌词、试听检测、复核与修封面） |
| `.agents/skills/` | 场景化 Skill 套件：`ipod-router`（总控 + `references/ipod-nano-5-spec.md`）、`ipod-import`（导入）、`ipod-maintain`（维护）、`ipod-playlist`（歌单）、`ipod-sync`（同步） |
| `scripts/iopenpod_sync.py` | 基于 Windows UI Automation 的 iOpenPod 半自动同步脚本 |
| `scripts/embed_lyrics.py` | 跨目录找 `.lrc` 写进 MP3 `USLT`（默认校验音频区 MD5） |
| `scripts/netease_order.py` | 按网易云歌单生成 `.m3u8` / 改名计划（支持排除列表） |
| `scripts/audit_library.py` | 逐帧深度体检并导出 CSV |
| `scripts/gen_audit_report.py` | 把体检 CSV 转成三页 Excel 报告 |
| `scripts/_env.py` / `_exclusions.py` | 零第三方依赖的 `.env` 读取与排除曲目匹配模块 |
| `lrc2uslt.py` | 轻量单目录同名 `.lrc` → `USLT` 写入脚本 |
| `tests/` | 19 项自动化回归测试（在临时目录用假音频跑，不碰真实曲库和设备） |
| `docs/工具集使用指南.md` | 更详细的大白话全功能教程 |
| `docs/designs/iopenpod_sync_automation.md` | iOpenPod 半自动同步设计与安全边界文档 |

### 跑一遍自动化测试

```powershell
& ".\.python\python.exe" -m unittest discover -s ".\tests" -v
```

### 更多文档与许可

- 详细操作教程：[docs/工具集使用指南.md](./docs/工具集使用指南.md)
- 更新日志：[CHANGELOG.md](./CHANGELOG.md)
- 简洁命令速查：[使用说明.txt](./使用说明.txt)
- 工作区规则与约定：[AGENTS.md](./AGENTS.md)
- iOpenPod 同步设计文档：[docs/designs/iopenpod_sync_automation.md](./docs/designs/iopenpod_sync_automation.md)

本项目采用 [MIT License](./LICENSE) 开源。
