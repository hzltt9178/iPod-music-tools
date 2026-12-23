# iPod 音乐预处理工具链（网易云 → iPod nano 5）

本工作区用于管理与运行网易云音乐（`.ncm` / `mp3+lrc`）到 **iPod nano 5（16GB）** 的全流程预处理工具链，已实现独立 Python 运行时、`.env` 本地路径配置、Git 版本管理与自动化回归测试。

## 目录结构与工具入口

- `.agents/skills/` — **场景化 Skill 家族（1 总控 + 4 子技能）**
  - `ipod-router/` — 总控路由与跨阶段编排（`references/ipod-nano-5-spec.md`）
  - `ipod-import/` — 新歌/专辑/合辑预处理入库（`scripts/ipod_nano_prep.py`）
  - `ipod-maintain/` — 曲库复核、补歌词、修封面、故障排查与回归测试
  - `ipod-playlist/` — 网易云歌单顺序 `.m3u8` 与排除规则
  - `ipod-sync/` — `iOpenPod` UIA 半自动安全同步引导与回滚
- `scripts/ipod_nano_prep.py` — **主力全流程预处理脚本（v1.1）**
  - 支持 `.ncm/.mp3/.flac/.m4a/.wav` 解码（自动回溯原 `.ncm` 目录匹配 `.lrc` 与封面）、转码/合规复用、ID3v2.3 全量重写、网易云 JSON/QRC/制作人白名单歌词清洗与纯音乐占位、封面 600px 归一化与 `APIC type=3` 修正、iTunes `trackTimeMillis` 试听片段检测、`--name-style {track-title,artist-title}`、并发 `--verify-only`、自带音频区 MD5 校验的 `--fix-cover`
- `scripts/_env.py` — 轻量零依赖 `.env` 加载模块，自动读取仓库根目录 `.env`（参见 `.env.example`）中的本机路径配置
- `scripts/_exclusions.py` — 轻量零依赖排除曲目规则加载与双侧归一化匹配模块（供 `netease_order.py` 与 `iopenpod_sync.py` 共用）
- `scripts/iopenpod_sync.py` — 基于 Windows UI Automation（`pythonnet` + `WPF\UIAutomationClient.dll`）的单目录一次对齐半自动同步脚本（支持 `--probe`、`--dry-run`、前置校验、容器级 `3  Review` 汇总、显式确认 + TOCTOU 二次复读后触发 `executeSync`、三段通俗中文人工交接）
- `scripts/embed_lyrics.py` — 跨目录将 `.lrc` 写入 MP3（支持 `--music` / `--lrc-dir` / `--dry-run` / `--write-placeholder`，默认读取 `.env` 中的 `IPOD_STAGING_DIR` 与 `IPOD_LRC_DIRS`，兼容 `NN - 曲名` 标签回退匹配，写入默认做音频区 MD5 校验）
- `scripts/audit_library.py` — 逐帧体检（支持 `--root` / `--report`，默认读取 `.env` 中的 `IPOD_STAGING_DIR` 与 `IPOD_AUDIT_CSV`，已补齐 ID3v2.3 与 `APIC type=3` 及封面超限检查，兼容 `艺人 - 曲名` 与 `NN - 曲名` 命名）
- `scripts/gen_audit_report.py` — 将体检 CSV 转为三 Sheet Excel 报告（支持 `--src` / `--out` / `--scope`，默认读取 `.env` 与 `AUDIT_OUT` 环境变量防占用）
- `scripts/netease_order.py` — 按网易云歌单清单（txt/csv/tsv/json/m3u8）生成 M3U8、匹配报告，或通过 `--rename-prefix` / `--apply-rename` 调整文件名顺序（支持 `--exclude-file` / `IPOD_EXCLUDED_FILE` 排除曲目；退出码：`0` 全匹配或全部被排除 / `2` 有未匹配 / `1` 参数或环境错误）
- `tests/test_toolchain.py` — 自动化回归测试套件（9 项用例，基于合成音频/封面在临时目录运行，零污染）
- `tests/test_iopenpod_sync.py` — `iopenpod_sync.py`、`_exclusions.py` 与 `netease_order.py --exclude-file` 自动化单元测试（无真机依赖）
- `lrc2uslt.py` — 同目录同名标准 `.lrc` 快写 USLT（不含网易云 JSON 清洗）
- `ncmdump/ncmdump.exe` — 网易云 `.ncm` 解密工具 v1.5.1（本地存放，不入库）
- `iOpenPod/iOpenPod.exe` — 唯一 iPod 同步入口（v2.1.4，纯 Qt 图形界面，**无同步 CLI**，已提供 `scripts/iopenpod_sync.py` UIA 半自动引导脚本，本地存放不入库）
- `ipod_db_backup_*/` — iPod 数据库备份快照（**严禁删除或覆盖**，已加入 `.gitignore`）
- `.env` / `.env.example` — 本机实际目录配置（`.env` 仅本地保存、不入库）与脱敏配置模板

## 运行环境（已独立脱钩，不要重装 Python）

- **独立 Python 解释器**：`.\.python\python.exe`（Python 3.13，已预装 `mutagen`、`zhconv`、`openpyxl`、`PyYAML`、`pythonnet`、`psutil`；另有快捷脚本 `.\py.cmd`）
- **外部工具**：`ffmpeg`、`ffprobe`、`fpcalc` 已在 PATH 中；`ncmdump.exe` 在 `.\ncmdump\ncmdump.exe`（或由 `.env` 中 `IPOD_NCMDUMP` 指定）

常用调用模板（在工作区根目录执行，PowerShell）：
```powershell
$PY = ".\.python\python.exe"
$S  = ".\scripts\ipod_nano_prep.py"

& $PY $S "<输入目录>" -o "<输出曲库目录>" --name-style artist-title --dry-run
& $PY $S --verify-only "<输出曲库目录>"
& $PY $S --fix-cover "<输出曲库目录>"
& $PY -m unittest discover -s ".\tests" -v
```

## 关键规则与红线

1. **ID3 写入规范**：只动标签不动音频时使用 `mutagen`，一律写入 **ID3v2.3 + UTF-16**（`tag.save(path, v2_version=3)`），USLT 固定 `encoding=1, lang="chi"/"eng", desc=""`，APIC 必须为 `type=3`（front cover）；**纯音乐 / 无外部 `.lrc` 且无内嵌歌词的曲目**默认统一写入占位歌词 `USLT(encoding=1, lang="chi", desc="", text="纯音乐，请欣赏")`（与主库既有纯音乐一致，传 `--lyrics-placeholder ""` 可关闭）。禁止写 ID3v2.4 / UTF-8 或 `APIC type=0`。
2. **先检查再修改**：任何批量处理、改标签、改名或删除前，先用 `--dry-run` / `--verify-only` 复核并向用户报告诊断；**所有删除、重命名操作必须先征得用户同意**。
3. **音频无损验收**：只改标签（补歌词、修封面）的批量操作，必须校验“跳过 ID3 头部后的音频区 MD5 不变”（`--fix-cover` 与 `embed_lyrics.py` 已内置自动校验）。
4. **禁止直接操作 iPod 数据库**：绝不直接读写 `iPod_Control` / `iTunesDB`；同步仅能通过 `.\iOpenPod\iOpenPod.exe` 手动完成，或通过 `scripts/iopenpod_sync.py` 在**显式确认 + TOCTOU 二次复读**一致后代点 `executeSync`（点 Sync 前务必核对右上角 Net 数值与变更分组；若异常切勿放行）。
5. **尊重原始元数据**：除用户明确要求或指定 `--album` 外，不擅自更改歌名、艺人名或专辑名；文件名中 Windows 非法字符被替换为 `_` 属正常现象，不要批量回改。
6. **试听片段判定**：以 iTunes `trackTimeMillis` 为基准，本地时长 `< 官方 - max(12s, 官方*12%)` 才判为不完整；查不到官方时长直接放行。联网检索固定 `country=tw/hk/jp/us`（大陆区返回 0 条），繁体统一 `zhconv` 转简体。
7. **外部曲库路径（由 `.env` 配置）**：
   - 本机真实主曲库目录（`IPOD_LIBRARY_DIR`）、待导入目录（`IPOD_STAGING_DIR`）与外部歌词目录（`IPOD_LRC_DIRS`）统一维护在根目录 `.env` 中（首次使用请从 `.env.example` 复制并修改；`.env` 不入库）。
   - 执行曲库处理前，如用户未显式传入目录，优先读取 `.env` 中的本地路径配置。

## 已知坑与对策

- **PowerShell 送回收站**：本机策略拦截 `Add-Type` / `New-Object -ComObject`；送回收站需用 Python `ctypes` 调 `shell32.SHFileOperationW`（`FOF_ALLOWUNDO|FOF_NOCONFIRMATION|FOF_SILENT|FOF_NOERRORUI`）。
- **Excel 报告被占用**：写体检 `.xlsx` 若报 `PermissionError`，设置 `AUDIT_OUT=<备用输出.xlsx>` 或传 `--out` 另存并提示用户关闭后替换。
- **iOpenPod Media Tools 报错**：若提示 `Install Missing Tools` 失败（`exit -1978335189`），实际 `ffmpeg` 已在 WinGet 包目录，直接重启 iOpenPod 即可，不要再点安装。
- **mutagen 清空帧**：对内存标签对象不要调 `tag.delete()`，应遍历 `for k in list(tag.keys()): del tag[k]`。
- **交付偏好**：沟通直接、不绕弯；**以后不再生成体检报告文件（CSV/Excel）**，每次按用户指定处理完歌曲后，直接在对话中简洁输出处理结果即可。
