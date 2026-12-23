# iOpenPod 单目录一次对齐半自动同步脚本设计

*   **Author:** hzltt9178
*   **Status:** Implemented (2026-12-23; B1 & `4  Sync` Live Probes Completed)
*   **Date:** 2026-12-23

--------------------------------------------------------------------------------

## Overview

本设计在 Windows 本机新增半自动同步辅助脚本 [`scripts/iopenpod_sync.py`](../../scripts/iopenpod_sync.py) 与共享排除规则模块 [`scripts/_exclusions.py`](../../scripts/_exclusions.py)，并最小增量扩展 [`scripts/netease_order.py`](../../scripts/netease_order.py) 支持排除清单过滤。脚本配合 `iOpenPod.exe`（v2.1.4）完成 16 GB iPod nano 5 的“曲库 + `.m3u8` 歌单”单目录一次对齐同步：前置检查设备挂载、工具与 `.m3u8` 有效性，使用已预装的 `pythonnet` 与 Windows 系统 `UIAutomationClient.dll` 读取界面控件树并推进到 **`3  Review`** 预览页，汇总容量变化、增删分组统计与歌单对齐计划后强制暂停；用户显式确认后，脚本**再次复读界面状态防并发漂移（TOCTOU）**，确认一致才点击 `executeSync` 并等待完成。

## The Problem

目前用户的同步流程依赖多个手工环节，存在三类问题：

1. **手工步骤重复且易遗漏前置检查**：每次更新 `.m3u8`（例如 `D:\Music\iPod\示例歌单.m3u8`）或补齐新歌后，需要手动打开 `iOpenPod.exe`、确认源目录与开关、进入 `Sync with Host` 并核对 `Net`（净容量变化）与歌单状态，容易漏掉排除曲目（例如项目黑板 `playlist-excluded-tracks` 中记录的永久排除曲目）或忽略 `.m3u8` 中的失效路径。
2. **源目录配置与歌单位置错位**：2026-12-23 实测时，`iOpenPod.exe` 的 `Choose Media Folders` 仍指向 `D:\Music\iPod\staging`（新歌预处理中转目录），而 `.m3u8` 位于 `D:\Music\iPod` 根目录，导致 `3  Review` 页面的 `syncPlaylistReviewDetail` 显示 `No Host Playlists to sync.`。
3. **误操作代价高且不能绕过 `iOpenPod.exe`**：`iOpenPod.exe` v2.1.4 无同步 CLI，且 [`AGENTS.md`](../../AGENTS.md) 规则 4 禁止直接读写 `iPod_Control` / `iTunesDB`。若采用截图 OCR 或固定坐标点击，一旦读错 `Net` 或误点弹窗（如本机已知失败弹窗 `Install Missing Tools`，报错 `exit -1978335189`，尽管 WinGet 下 `ffmpeg`/`ffprobe`/`fpcalc` 实际已安装），可能造成重复灌库或误删曲目。

2026-12-23 已在 `iOpenPod.exe` v2.1.4 上完成主界面、`Choose Media Folders`、`Folder settings`、`2  Select Media` 与 `3  Review` 的只读 UI Automation（下文简称 UIA）探测，观测到可用 `AutomationId`（注：**尚未覆盖**真实 `.m3u8` 下的 `reconcileSyncPlaylists` 与 `executeSync` 写入后的 `4  Sync` 状态；跨版本稳定性未验证，升级后需用 `--probe` 复检）。

## Goals

*   **零直接改库**：脚本绝不读取、解析、备份或写入 `iPod_Control` / `iTunesDB`（含只读备份）；所有 iPod 写入均通过 `iOpenPod.exe` 完成。
*   **单目录一次对齐**：以 `IPOD_LIBRARY_DIR`（示例为 `D:\Music\iPod`）作为唯一源目录，校验 `scanAudio`、`scanPlaylists` 与 `recurseMediaFolder` 均为 `On`，在一次 `Sync with Host` 流程内预览并同步新歌与 `.m3u8` 歌单。
*   **前置拦截与排除规则统一**：启动同步前校验 iPod 挂载、`iOpenPod.exe` 与外部工具（复用 [`ipod_nano_prep.py`](../../.agents/skills/ipod-music-prep/scripts/ipod_nano_prep.py) 中的 `find_exe()`）、`.m3u8` 编码（`utf-8-sig`）与音频路径存在性；通过共享模块 `scripts/_exclusions.py` 在 `scripts/netease_order.py`（生成阶段）与 `scripts/iopenpod_sync.py`（同步前置阶段）使用一致的归一化规则拦截排除曲目，不在受跟踪代码中硬编码个人曲目名。
*   **零新依赖 UIA 交互**：复用 `.\.python\python.exe` 已预装的 `pythonnet`、`psutil` 与 Windows 系统 `UIAutomationClient.dll`（不调用 PowerShell `Add-Type` 或 `ComObject`，绕开本机策略拦截），不使用 OCR 或固定屏幕坐标。
*   **强制确认闸门 + 防 TOCTOU 二次复读（保留代点 `executeSync`）**：在 `3  Review` 只读汇总 `Used`、`Net`、`Remaining`、各 `syncReviewGroup` 的 `selected/total`、`pageHeader.pageMeta`、`executeSync` 当前按钮文案（如 `0` 变化时为 `Refresh Library`）、`reconcileSyncPlaylists` 状态与明细；绝不修改任何分组勾选状态（不点 `Select All` 或代勾 `Remove Items`）。用户输入对应确认词后，**脚本立即复读一次界面状态**：若页面已离开 `syncReviewPage`、出现未知弹窗、筛选/搜索框非空，或任一关键数值/勾选状态发生变化，立即放弃点击并打印差异要求重新确认。
*   **异常即停并输出通俗中文三段指引**：凡遇到需要人工接管的场景（未知弹窗、控件缺失、源目录或开关不符、`Remove Items > 0`、`Net`/总变更异常、多余 `.m3u8`），立即停止自动点击，并固定按三段通俗中文说明：① `【现在的情况】`、② `【为什么停下】`、③ `【你接下来怎么做】`（技术 ID 或窗口标题仅放末尾一行 `[排查信息]`）。

## Non-Goals

*   不实现无人值守自动写入（不得跳过确认闸门）。
*   不通过 Python 直接读写 `iPod_Control` / `iTunesDB`，也不自动复制或恢复 `ipod_db_backup_*\`。
*   不修改或重新编译 `TheRealSavi/iOpenPod` 上游源码。
*   不依赖截图 OCR、固定屏幕坐标或主机端同步基线清单文件（避免与手工同步产生漂移）。
*   不自动删除曲库中的 `.mp3` 或 `.m3u8` 文件，也不新增额外的 CSV/Excel 体检报告（注：现有 `scripts/netease_order.py` 本身仍会按既有逻辑输出 `匹配报告.csv`，不在本次改动中删除）。
*   不承担网易云歌单抓取或 `.ncm`（网易云加密音频）转码（继续由现有流程与 [`ipod_nano_prep.py`](../../.agents/skills/ipod-music-prep/scripts/ipod_nano_prep.py) 负责）。

## Open Questions (Pre-Coding Gates)

*   无阻塞项（B1 与 B2 均已于 2026-12-23 完成实机 UIA 探测与真实同步验证，见下方 `Resolved Decisions` 与 `AutomationId` 映射表）。

## Resolved Decisions

*   **多余 `.m3u8` 处理**：因 `recurseMediaFolder` 保持 `On`，若扫描 `IPOD_LIBRARY_DIR`（含子目录）发现多个或非期望 `.m3u8`，**仅告警并列出完整文件清单供人工确认**，不做硬阻断；对非期望/子目录 `.m3u8` 中的脏条目同样只作告警列出，仅对主/期望活跃 `.m3u8`（`IPOD_EXPECTED_M3U8`）执行硬阻断。
*   **`3  Review` 勾选策略（策略 1）**：脚本绝不修改任何分组的勾选状态（不点 `Select All`，不勾选/取消 `Remove Items` 等）；只读汇总各分组 `selected/total`，若 `Remove Items` 的 `selected > 0` 则输出高亮警告并由用户在 `iOpenPod` 界面手动处理。
*   **写入边界（B2 选项 B）**：保留脚本在显式确认 + TOCTOU 二次复读一致后代点 `executeSync`，并同步修订 [`AGENTS.md`](../../AGENTS.md) 规则 4。
*   **排除清单单一来源**：通过 `scripts/_exclusions.py` 统一加载 `IPOD_EXCLUDED_FILE`（或 CLI `--exclude-file`），个人排除曲目不硬编码进 Python 源码；项目黑板 `playlist-excluded-tracks` 作为人工记录源。
*   **B1 歌单覆盖实测结论（2026-12-23）**：
    *   `iOpenPod` v2.1.4 原生支持原地覆盖已有 iPod 歌单（`Choose Playlist match` 弹窗明确提示：`Sync will use the name, entries and order from the Host Playlist.`），匹配后表格 `Changes` 显示 `Rename · Reorder`，状态标签为 `Chosen in Review`，同步结果确认为 `1 Playlist updated.`。
    *   当 `.m3u8` 与 iPod 上现有歌单名不一致（例如新歌单名 vs 旧歌单名）时，`iOpenPod` 默认填入 **`Create new Playlist`**（`Create · N added, 0 removed`）。因此脚本在 `3  Review` 必须读取 `syncPlaylistReviewChanges` 表格 3 列；**一旦发现 `On iPod` 为 `Create new Playlist`，强制升级提示并可选通过 `changePlaylistMatch` 读取 `playlistSyncTargets` 列出现有 iPod 歌单**，严防误新建重复歌单。
*   **B2 `4  Sync` 状态判定实测结论（2026-12-23）**：
    *   **关键实测避坑**：`4  Sync` 进行中 `appStatusBar.activeStatusesButton` 仍为 **`Active statuses (0)`**，因此**严禁**依赖 `activeStatusesButton` 判断同步是否结束。
    *   权威进行中信号：`syncExecutionPage` 出现，`syncExecutionTitle == "Syncing the selected changes"`，阶段标签 `syncExecutionStage1..7`（`✓`/`●`/`○`）与 `appStatusBar == "Sync in progress — keep the iPod connected"`。
    *   权威完成信号：`syncResultView` 出现，读取 `syncResultTitle`（成功为 `"Sync completed successfully"`）、`syncResultSummary`（如 `"314 changes saved to your iPod. 1 Playlist updated."`）、`syncResultNoIssues`（成功无告警为 `"No warnings or errors were reported."`），以及 `appStatusBar == "Sync result"`。若 `syncResultView` 出现但 `syncResultTitle` 不含成功字样或缺少 `syncResultNoIssues`，则判为存在告警/失败（退出码 `1` 并按三段通俗中文展示界面原文）。

## Critical User Journeys (CUJs)

### CUJ 1: 正常增量同步（新歌 + 更新后的 `.m3u8` 歌单）

*   **Given**: iPod nano 5 已挂载（如作者本机 `F:`），新歌与最新 `.m3u8` 已位于 `IPOD_LIBRARY_DIR`（不含排除曲目），`.env` 已从 `.env.example` 复制并配置好。
*   **When**: 用户运行 `scripts/iopenpod_sync.py`，脚本完成前置检查、连接/启动 `iOpenPod.exe`、校验单目录 `IPOD_LIBRARY_DIR` 且 `scanAudio`/`scanPlaylists`/`recurseMediaFolder` 均为 `On`、等待扫描完成进入 `2  Select Media` → `3  Review`。
*   **Then**: 打印设备摘要、`Used`/`Net`/`Remaining`、`pageMeta`、每个分组的 `selected/total`、`Sync Playlists` 状态与明细以及 `executeSync` 当前按钮文案后暂停。用户输入确认词后，脚本复读界面核验无漂移，再点击 `executeSync` 并等待 `4  Sync` 完成（若用户取消，脚本不点击 `executeSync` 或 `cancelSyncReview`，退出码 `3`）。

### CUJ 2: `Net` / 变更量异常或 `Remove Items > 0` 拦截

*   **Given**: `3  Review` 页面显示异常 `Net`（例如超过 `--max-net-gib` 默认 `1.0 GiB`，或无法解析）、高额总变更（例如 `Net: +0 B` 但同时存在大量 `Add` 与 `Remove` 相互抵消）、或 `Remove Items` 分组 `selected > 0`。
*   **When**: 脚本读取并汇总风险项，输出高亮警告与升级确认词（`CONFIRM-DELETE` / `CONFIRM-NET` / `CONFIRM-DELETE-AND-NET`）。
*   **Then**: 用户拒绝确认或去界面取消勾选后，脚本不写入或触发二次复读重新展示新快照；若用户确认放行前状态已被改动，TOCTOU 复读立刻阻止点击并重新提示。

### CUJ 3: 前置校验拦截脏活跃 `.m3u8` 或排除曲目

*   **Given**: 活跃/期望 `.m3u8` 含排除曲目（如 `示例排除曲目 — 示例艺人`）、存在失效路径或编码损坏，或未检测到可移动盘符。
*   **When**: 用户启动同步脚本。
*   **Then**: 在操作 `iOpenPod.exe` 前直接阻断退出（退出码 `2`），按三段通俗中文列出具体文件、行号与修复办法。

### CUJ 4: 未知弹窗、ID 缺失或界面变化熔断

*   **Given**: 弹出 `Install Missing Tools` 等非白名单模态窗、版本升级导致关键 `AutomationId` 缺失、或检测到多个 `iOpenPod.exe` / 权限不一致（UIPI）。
*   **When**: 脚本推进任一步骤时检测到异常。
*   **Then**: 立即停止所有自动点击（绝不点 `Install Missing Tools` 或盲点坐标），按三段通俗中文说明情况、停下原因及下一步手工操作，并在末尾附一行 `[排查信息]`。

## Technical Plan (Architecture)

### 整体架构与数据流

```text
[.env + CLI 参数]
       │
       ▼
(1) 前置检查层（仅电脑端，不碰 iPod_Control）
    ├─ 复用 ipod_nano_prep.find_exe() 校验 ffmpeg / ffprobe / fpcalc；定位 iOpenPod.exe
    ├─ 用 psutil.disk_partitions 检查可移动盘符（不读 iPod_Control；仅作粗检）
    └─ 扫描 IPOD_LIBRARY_DIR 下全部 .m3u8（跳过 _需处理\ 与 _解码中\）：
         • utf-8-sig 读取，捕获 UnicodeDecodeError / OSError
         • 调用 scripts/_exclusions.py 统一规则检查 #EXTINF 与路径行
         • 活跃/期望 .m3u8 有错误 → 硬阻断（退出码 2）
         • 多个 / 非期望 / 子目录 .m3u8（或发现 0 个）→ 告警列清单，人工确认 Y 继续
       │
       ▼
(2) UIA 驱动层（pythonnet + 系统 WPF\UIAutomationClient.dll，COM STA）
    ├─ 通过 QApplication.MainWindow 归属及 exe 路径收集全部关联 PID（兼容 PyInstaller 双进程）
    ├─ 检查多实例与 UIPI 权限；检查非白名单 ControlType.Window 模态弹窗
    └─ 读取 deviceCard 确认已加载目标 iPod（曲目数/容量/数据库占用）
       │
       ▼
(3) 单目录源配置校验（1  Sources: mediaFoldersDialog）
    ├─ 点击 syncWithHost 打开 QApplication.mediaFoldersDialog（MainWindow 的 depth=1 子窗口）
    ├─ 校验 mediaFolderRow 数量 == 1 且路径（Windows normcase+abspath）== IPOD_LIBRARY_DIR
    ├─ 幂等展开 mediaFolderSettingsButton（仅 ToggleState == Off 时点击）
    └─ 校验 scanAudio / scanPlaylists / recurseMediaFolder 均为 On（否则退出码 2 交接人工）
       │
       ▼
(4) 扫描推进与容器级快照读取（2  Select Media → 3  Review）
    ├─ 点击 syncMediaFolders（实测仅进入预览，不写 iPod）
    ├─ 等待 syncSelectionPage 可见，且 activeStatusesButton == "Active statuses (0)"
    │  并连续 2 次轮询 syncStorageDelta 与 reviewSyncSelection.IsEnabled == True 稳定
    ├─ 点击 reviewSyncSelection 等待 syncReviewPage 可见
    └─ 容器级只读采集：
         • Used / Net / Remaining（syncStorageCurrent/Delta/Remaining）
         • pageHeader.pageMeta 与 syncReviewSummary、executeSync 当前按钮文案
         • 遍历 syncReviewGroups 下每个 syncReviewGroup 容器，分别读 Title/Selected/Count
         • 校验各分组 selected 之和 == pageMeta 声明的选中数（不一致则告警/中止）
         • 读 reconcileSyncPlaylists 状态、syncPlaylistReviewDetail 及筛选/搜索框是否为空
       │
       ▼
(5) 强制人工确认闸门 + TOCTOU 二次复读
    ├─ 打印摘要与风险警告（含 Remove>0、Net 超阈值/无法解析、高额总变更、歌单开关 Off）
    ├─ --dry-run → 在此安全结束（退出码 0，不点击 executeSync）
    ├─ 要求输入对应确认词（不区分大小写，严禁空回车）：
    │    • 无风险：SYNC
    │    • 仅 Remove > 0：CONFIRM-DELETE
    │    • 仅 Net/总变更/解析异常：CONFIRM-NET
    │    • 同时触发：CONFIRM-DELETE-AND-NET
    │    • 另：若 syncPlaylistReviewChanges 任一行 On iPod == "Create new Playlist"，
    │      高亮提示可能存在旧歌单未匹配，列出建议（通过 Change match… 匹配已有歌单）
    ├─ 确认后立即执行 TOCTOU 复读：核验仍在 syncReviewPage、无新弹窗、
    │  筛选/搜索为空，且 Net/pageMeta/分组/歌单表格/歌单开关/executeSync 文案与快照一致
    │    └─ 若不一致 → 绝不点击，打印变化差异并重新回到确认闸门
    └─ 一致 → 点击 executeSync，轮询 syncExecutionPage（syncExecutionTitle /
       syncExecutionStage1..7 / appStatusBar）直至出现 syncResultView，
       核验 syncResultTitle == "Sync completed successfully" 输出 syncResultSummary 退出 0
```

### Key Components

1. **配置与路径解析（复用 [`scripts/_env.py`](../../scripts/_env.py)）**
   * 新增环境变量（均写入 [`.env.example`](../../.env.example)）：
     * `IPOD_OPENPOD_EXE`：可选；未设置时按顺序查找 `REPO_ROOT / "iOpenPod" / "iOpenPod.exe"` → `git rev-parse --git-common-dir` 父目录下 `iOpenPod\iOpenPod.exe`（兼容 git worktree）。
     * `IPOD_EXPECTED_M3U8`：可选，分号分隔的期望主 `.m3u8` 文件名；未设置且仅发现 1 个 `.m3u8` 时不告警，发现 > 1 个时全部列出告警。
     * `IPOD_EXCLUDED_FILE`：可选，单义文件路径（排除曲目清单文本文件，UTF-8/BOM，每行一条关键字或 `歌名 — 艺人`，忽略空行与 `#` 注释）。若显式配置了路径但文件不存在，直接报配置错误而非当成字面量关键字。
   * 已有环境变量 `IPOD_LIBRARY_DIR`（复用）与 `IPOD_FFMPEG` / `IPOD_FFPROBE`（由 `ipod_nano_prep.find_exe()` 复用）。

2. **共享排除模块（[`scripts/_exclusions.py`](../../scripts/_exclusions.py)）**
   * 统一提供 `normalize_match_text(text)`（沿用 `netease_order.py` 的 NFKC + 小写 + 去括号外/全部标点与空白策略，即 `norm_keep_brackets` 口径，确保 Windows 文件名替换 `_` 或空格差异不会漏配）、`load_exclusions(path)`、`matches_exclusion(terms, *fields)`（对每个字段与排除词**双侧归一化**，并逐字段或带不可见分隔符匹配，避免跨字段误拼，同时覆盖 `"歌手 - 歌名"` 反转情况）。
   * 两个脚本统一通过 `sys.path.insert(0, str(Path(__file__).resolve().parent))` 导入 `_exclusions` 与 `_env`（与仓库现有 `scripts/audit_library.py`、`scripts/embed_lyrics.py`、`scripts/gen_audit_report.py` 约定一致）。

3. **前置检查与 `.m3u8` 校验器**
   * 工具校验直接调用 `ipod_nano_prep.find_exe()`（涵盖显式环境变量、`PATH` 与 WinGet `Gyan.FFmpeg*` 目录）；`fpcalc` 复用同一函数检索 `fpcalc.exe` / `fpcalc`。
   * 磁盘检查仅使用 `psutil.disk_partitions(all=False)` 判断是否存在可移动盘符；多盘符时仅提示已发现盘符，以 Step (2) 中 `iOpenPod` 的 `deviceCard` 作为权威设备判定（不碰 `iPod_Control`）。
   * `.m3u8` 检查：大小写不敏感匹配 `.m3u8`，跳过 `_需处理\` 与 `_解码中\` 子目录；使用 `utf-8-sig` 读取；同时检查 `#EXTINF` 标题行与音频路径行是否命中排除词；若发现 0 个 `.m3u8` 则告警确认是否仅同步歌曲。

4. **UIA 适配器（延迟导入 `pythonnet`/`clr`）**
   * 显式初始化 COM STA 线程（并提醒需与 `iOpenPod.exe` 同一权限级别）。
   * 原语：`find_by_id_suffix(root, suffix, timeout_sec)`、`find_all_by_id_suffix(root, suffix)`、`read_text(el)`、`read_toggle_state(el)`（显式处理 `Indeterminate`/不支持模式）、`invoke_button(el)`。
   * 窗口与弹窗守卫：扫描关联 PID 的顶层与 `MainWindow` 直接 `ControlType.Window` 子节点（白名单：`QApplication.MainWindow`、`QApplication.mediaFoldersDialog`、`QApplication.playlistMatchDialog`），忽略 `ToolTip`、菜单与输入法候选窗；遇到未知弹窗立即抛 `UnexpectedModalError`。
   * **禁止能力**：类接口不提供任何点击 `syncReviewSelectAll`、`toggleAllSyncMedia`、`syncReviewGroupCheck` 或未知弹窗按钮的方法。

5. **通俗中文交接器（`handoff_to_human`）**
   * 固定输出 `【现在的情况】`、`【为什么停下】`、`【你接下来怎么做】` 三段，末尾单列一行 `[排查信息] ...`。

6. **风险判定与单位解析（去掉死规则）**
   * 仅保留可验证且不重叠的判定规则：
     * 任一标题含 `remove`（不区分大小写）的分组 `selected > 0` → `RISK_DELETE`；
     * `Net` 无法解析（返回 `None`）、`abs(net_bytes) > max_net_bytes`（默认 `1.0 GiB` = `1024**3`，CLI 参数 `--max-net-gib`）、或总变更计数异常（如 `pageMeta` 中任意高额 `Add`/`Update`/`Replace` 同步出现且 `Net` 接近 0，默认阈值为 `abs(net_bytes)` 不及 `max_net_bytes` 但 `remove_total_selected > 0` 或 `add_count` 达到基线告警值，具体在 B1 实测后对齐文案）→ `RISK_NET`；
     * `reconcileSyncPlaylists == Off` 且前置检查发现有效 `.m3u8` → 输出提示性告警（不硬阻断）。
   * 移除原方案中在默认 `1.0 GiB` 下永远不会触发的 `0.5 * used_bytes`（`2.85 GiB`）死规则，也移除未定义的“待新增曲目预估体积”。
   * `parse_net_bytes(text)` 支持可选 `Net:` 前缀、`+`/`-`/`−` 符号，二进制 `KiB/MiB/GiB` 按 `1024^n`、十进制 `kB/KB/MB/GB` 按 `1000^n`，使用 `round()` 返回整数；`parse_group_selected(text)` 使用正则 `r"(\d+)\s+of\s+(\d+)\s+selected"`，匹配失败抛 `UiContractError`（宁可停下不误放行）。

### `AutomationId` 映射表（`iOpenPod` v2.1.4，2026-12-23 全链路实测；共 22 行）

| 界面 / 阶段 | 用途 | `AutomationId` 末尾标识 | 控件类型 / 动作 |
| :--- | :--- | :--- | :--- |
| 主窗口 | 窗口根容器 | `QApplication.MainWindow` | `Window`（只读） |
| 主界面侧栏 | 设备名 | `deviceCard.deviceName` | `Button`（只读） |
| 主界面侧栏 | 型号 / 曲目数（示例 `534 tracks · 40.2 hours`） | `deviceCard.deviceModel` / `deviceCard.deviceSummary` | `Text`（只读） |
| 主界面侧栏 | 容量 / 数据库占用（示例 `5.7 GiB` / `158.9 kB`） | `deviceCard.deviceMetricValue` / `deviceCard.deviceDatabaseValue` | `Text`（只读） |
| 主界面侧栏 | 打开源目录弹窗 | `appSidebar.syncWithHost` | `Button`（点击） |
| 主界面侧栏 | 播放列表区（备用 / `--probe`） | `playlistSidebar.playlistSectionToggle` | `CheckBox`（只读） |
| `1  Sources` | 源目录子窗口容器（`depth: 1`） | `QApplication.mediaFoldersDialog` | `Window`（白名单） |
| `1  Sources` | 源目录行容器 / 路径 | `mediaFolderRow` / `mediaFolderRow.mediaFolderPath` | `Custom` / `Text`（只读） |
| `1  Sources` | 展开目录设置（`CheckBox`） | `mediaFolderRow.mediaFolderSettingsButton` | `CheckBox`（幂等展开） |
| `1  Sources` | 扫描开关（展开后才存在于树中） | `mediaFolderSettings.scanAudio` / `mediaFolderSettings.scanPlaylists` / `mediaFolderSettings.recurseMediaFolder` | `CheckBox`（`TogglePattern` 只读） |
| `1  Sources` | 进入扫描预览页 | `QDialogButtonBox.syncMediaFolders` | `Button`（点击，不写 iPod） |
| `2  Select Media` | 页面容器 | `syncSelectionPage` | `Group`（等待切换） |
| `2/3` 公共顶栏 | 设备 / 标题 / `Used` / `Net` / `Remaining` | `syncStorageBar.syncStorageDevice` / `syncStorageBar.syncStorageTitle` / `syncStorageBar.syncStorageCurrent` / `syncStorageBar.syncStorageDelta` / `syncStorageBar.syncStorageRemaining` | `Text`（只读） |
| `2  Select Media` | 进入评审页 | `syncWorkspaceFooter.reviewSyncSelection` | `Button`（点击） |
| `3  Review` | 页面容器 / 工作区切换容器 | `syncReviewPage` / `syncWorkspaceContent` | `Group` / `Pane`（等待切换） |
| `3  Review` | 变更总览与筛选框 | `pageHeader.syncPlanTitle` / `pageHeader.pageMeta` / `syncPlanPage.syncPlanResults` / `syncPlanActionFilter` / `syncPlanMediaFilter` / `syncPlanSearch` | `Text` / `ComboBox` / `Edit`（只读） |
| `3  Review` | 分组容器与子项（容器级遍历） | `syncReviewGroups` / `syncReviewGroup` / `syncReviewGroupCheck` / `syncReviewGroupToggle` / `syncReviewGroupTitle` / `syncReviewGroupSelected` / `syncReviewGroupCount` | `Group`/`Custom`/`CheckBox`/`Text`（只读） |
| `3  Review` | 歌单对齐、摘要与操作按钮 | `syncPlaylistReview.reconcileSyncPlaylists` / `syncPlaylistReviewDetail` / `PlaylistSyncReview.syncPlaylistReviewChanges` / `PlaylistSyncReview.changePlaylistMatch` / `syncReviewSummary` / `syncWorkspaceFooter.cancelSyncReview` / `syncWorkspaceFooter.executeSync` | `CheckBox`/`Text`/`Table`/`Button`（0 变更时 `executeSync` 为 `Refresh Library`；有变更时为 `Sync Selected`；表格含 `Host Playlist`、`On iPod`、`Changes` 3 列） |
| `3  Review` 弹窗 | 歌单匹配选择窗（`depth: 1` 子窗口） | `QApplication.playlistMatchDialog` / `playlistMatchDialog.dialogTitle` / `playlistMatchDialog.playlistMatchSearch` / `playlistMatchDialog.playlistSyncTargets` | `Window`/`Text`/`Edit`/`List`（白名单弹窗；`playlistSyncTargets` 列出 `Create new Playlist` 与已有 iPod 歌单） |
| `4  Sync` 执行中 | 执行页、阶段与进度 | `syncExecutionPage` / `syncExecutionTitle` / `syncExecutionStage1`..`syncExecutionStage7` / `syncExecutionStage` / `syncExecutionStageSummary` / `syncExecutionDetail` / `syncExecutionElapsed` / `cancelSyncExecution` | `Group`/`Text`/`Button`（只读轮询；注：执行中 `activeStatusesButton` 仍为 `(0)`） |
| `4  Result` 完成 | 结果页与操作按钮 | `syncResultView` / `syncResultTitle` / `syncResultDescription` / `syncResultSummary` / `syncResultNoIssues` / `finishSyncExecution` | `Group`/`Text`/`Button`（只读判定成功/告警） |
| 全局状态栏 | 状态与后台任务计数（示例 `Active statuses (0)`） | `QApplication.MainWindow.appStatusBar` / `appStatusBar.activeStatusesButton` | `StatusBar` / `Button`（仅 `2  Select Media` 扫描期依赖 `activeStatusesButton`） |

*(注：以上全部 `AutomationId` 均已在 `iOpenPod` v2.1.4 2026-12-23 实机探测验证，涵盖冷启动 → 连接 → `1  Sources` → `2  Select Media` → `3  Review` → `Choose Playlist match` → `4  Sync` → `4  Result` 全链路。)*

### 异常处理、回滚与退出码

*   **退出码矩阵**：
    *   `0`：同步完成，或 `--dry-run` / `--probe` 检查全部通过；
    *   `1`：参数/环境错误、`--probe` 发现当前页缺失 ID、UIA 熔断交接人工、或 `executeSync` 后超时/失败；
    *   `2`：前置校验硬阻断（未挂载可移动盘、活跃 `.m3u8` 命中排除曲目/失效路径/编码错误、源目录或扫描开关不符）；
    *   `3`：用户在告警确认或写入确认闸门主动取消（未写入 iPod）。
*   **写入前中止**：未发生任何 iPod 写入；脚本不擅自点击 `cancelSyncReview`，由用户决定保留现场或手动点 `Cancel`。
*   **写入中途失败（如数据线松动）**：脚本不自动重试、不强杀 `iOpenPod.exe`、不读写 `iPod_Control`，立即输出通俗中文提示：“**请勿直接拔盘；先查看 `iOpenPod` 界面提示**，若需回滚请使用你事先保留的数据库备份快照（如 `ipod_db_backup_*\`），脚本本身不介入数据库回滚。”（注：本设计不预设 `iOpenPod` 必然自动生成同步前备份。）

## Alternatives Considered

### Alternative A: 盲坐标点击 / 截图 OCR 自动化

*   **Pros**: 不依赖 Qt 是否暴露无障碍控件树，理论上适用于任意桌面程序。
*   **Cons**: 受 DPI 缩放、窗口位置、焦点抢占及弹窗影响大；OCR 可能把 `Net: +1.2 GiB` 误读为 `12 MB` 或读到未完成扫描的旧文本。
*   **拒绝原因**：实测已确认 `iOpenPod.exe` v2.1.4 暴露可用 `AutomationId`，无必要承担 OCR 误读与盲点坐标风险。

### Alternative B: 基于 `TheRealSavi/iOpenPod`（GPL-3.0）上游源码扩写 CLI / IPC Hook

*   **Pros**: 可直接读取内部 Sync Plan 对象，真正无界面执行。
*   **Cons**: 需单独搭建并维护 `iOpenPod` 开发与打包环境，长期跟随上游同步更新；对个人低频同步场景投入产出比过低。
*   **拒绝原因**：无需维护上游分支构建；当前采用 UIA 驱动现成 exe，升级后通过 `--probe` 自检即可。

### Alternative C: 纯引导启动器（不点击 `iOpenPod` 界面，全部手动点）

*   **Pros**: 零依赖 Qt 控件结构，软件升级后几乎不会失效。
*   **Cons**: 每次仍需手动点进 `Sync with Host`、打开预览并核对各项数字。
*   **拒绝原因**：改将方案 C 作为异常熔断后的降级兜底路径（配合通俗中文三段指引），而非主流程。

### Alternative D: 两阶段分离（先 `staging` 目录同步歌曲，再单独更新 `.m3u8`）

*   **Pros**: 歌曲同步与歌单更新故障完全隔离。
*   **Cons**: 每次需两轮扫描、两次确认，且需在 `Choose Media Folders` 中反复切换目录。
*   **拒绝原因**：`iOpenPod.exe` 原生支持在同一次 `Sync with Host` 中同时开启 `scanAudio` 与 `scanPlaylists`，选择单目录一次对齐。

### Alternative E: 双目录各自勾选（歌曲目录仅开 `Audio`，独立 `playlists\` 目录仅开 `Playlists`）

*   **Pros**: 歌曲与歌单目录物理隔离，不易扫到杂项 `.m3u8`。
*   **Cons**: 需维护额外 `.m3u8` 目录并调整生成输出路径。
*   **拒绝原因**：维持 `IPOD_LIBRARY_DIR` 单目录现状，改由前置检查对多余/非期望 `.m3u8` 告警列出清单供人工确认。

### Alternative F: 允许脚本自动勾选/取消 `3  Review` 页面分组

*   **对比策略**：
    *   策略 1（已采纳）：脚本不改任何勾选状态，发现 `Remove Items > 0` 强警告并交由人工处理。
    *   策略 2（拒绝）：允许脚本经确认后自动取消误勾的 `Remove Items`。
    *   策略 3（拒绝）：允许脚本主动确保新增/更新分组已勾选，跳过 `Remove Items`。
*   **Pros**: 策略 2/3 可减少部分界面手工勾选。
*   **Cons**: 增加脚本误改用户手工选择或触碰删除项的风险，与 `iOpenPod` 默认不勾选删除项的行为重叠。
*   **拒绝原因**：采用策略 1——脚本在 `3  Review` 严格只读，任何勾选调整均由用户在界面亲自完成。

## Non-Functional Requirements

*   **安全性与防误删**：绝不读写 `iPod_Control` / `iTunesDB`（含只读备份）；所有写操作前强制输入明确确认词（严禁空回车）并做 TOCTOU 二次复读；严禁自动点击 `Install Missing Tools`、`Select All` 或任何未知弹窗按钮。
*   **环境与依赖卫生**：仅使用 `.python\python.exe` 已预装的 `pythonnet`、`psutil` 及 Python 标准库，配合 Windows 系统 `WPF\UIAutomationClient.dll`（64 位 .NET Framework 4.x 前置条件）和 `psutil.disk_partitions`；不调用 PowerShell `Add-Type` 或 `ComObject`。
*   **性能与超时**：冷启动 `iOpenPod.exe` 实测约 27–34 秒，启动等待超时设为 `60s`（判定条件为 `QApplication.MainWindow` 可见且 `IsOffscreen == False`、`appSidebar.syncWithHost` 已存在）；扫描阶段轮询间隔 `1s`、超时 `180s`；`executeSync` 执行等待超时 `600s`（预估覆盖百首级转码/拷贝场景，超时不强杀，转交人工观察）。
*   **兼容性与可诊断性**：提供分阶段只读 `--probe` 自检；异常按三段通俗中文输出；不新增 CSV/Excel 报告。

## Risks & Limits

*   **UIA 跨版本脆性**：`AutomationId` 仅在 v2.1.4 观测到；升级 `iOpenPod` 后可能改名或重构布局。缓解：升级后先跑 `--probe` 与 `--dry-run`，运行中 ID 缺失立即熔断。
*   **虚拟化 / 滚出视口的分组行**：若 `syncReviewScroll` 下分组数量多或出现虚拟化行，单次遍历可能漏读。缓解：将各分组 `selected` 之和与 `pageHeader.pageMeta` 对账，不一致则禁止放行写入。
*   **UIPI 权限不匹配**：若 `iOpenPod.exe` 以管理员运行而脚本为普通权限，Windows UIPI 会拦截 UIA 读取/点击。缓解：检测到访问异常或空树时直接输出通俗中文提示用户以相同权限重启。
*   **PyInstaller 双进程 PID**：`--onefile` 启动会产生引导父进程与 GUI 子进程。缓解：按 `QApplication.MainWindow` 归属与 `exe` 路径收集关联 PID，避免漏检子进程弹窗。
*   **`.m3u8` 路径遍历与符号链接**：若 `followMediaFolderSymlinks` 开启或 `.m3u8` 指向外部异常目录，可能引入非预期文件。缓解：前置检查打印路径越界（超出 `IPOD_LIBRARY_DIR`）提示并列出完整 `.m3u8` 清单供人工核对。
*   **回滚边界**：脚本不介入 `iPod_Control` 备份与恢复；用户须在重大批量同步前自行确认存在可用的历史备份快照（如 `ipod_db_backup_*\`）。

## Detailed Implementation Plan

### 实现前前置关卡（已全部完成）

1. **B1 同名/异名中文歌单覆盖实测（已完成 ✅）**：确认 `iOpenPod` v2.1.4 支持通过 `Choose Playlist match`（`QApplication.playlistMatchDialog`）原地重命名并重排覆盖已有歌单（实测将旧歌单覆盖为新歌单名，结果 `1 Playlist updated.`）；同时确认默认未匹配时为 `Create new Playlist`，已在设计中纳入表格 3 列读取与强提醒。
2. **B2 `4  Sync` 状态实测（已完成 ✅）**：确认执行页为 `syncExecutionPage`（`syncExecutionTitle` / `syncExecutionStage1..7` / `appStatusBar == "Sync in progress — keep the iPod connected"`，注意 `activeStatusesButton` 始终为 `(0)`），完成页为 `syncResultView`（`syncResultTitle == "Sync completed successfully"` / `syncResultSummary` / `syncResultNoIssues`）。

### Phase 1: 共享排除模块与歌单生成过滤（独立可测）

#### 1. [`scripts/_exclusions.py`](../../scripts/_exclusions.py) (Create)
*   **Type / Scope**: Python 共享辅助模块（零第三方依赖）。
*   **Proposed Changes**: 提供 `normalize_match_text(text)`（复用 `NFKC + lowercase + 去标点空白` 口径）、`load_exclusions(file_path)`（`utf-8-sig`，文件不存在显式抛错）、`matches_exclusion(terms, *fields)`（双侧归一化，逐字段匹配避免跨界误拼，兼顾 `"歌手 - 歌名"` 顺序反转）。

#### 2. [`scripts/netease_order.py`](../../scripts/netease_order.py) (Modify)
*   **Type / Scope**: 现有歌单生成脚本（最小增量改动）。
*   **Proposed Changes**: 按仓库约定（同 `scripts/audit_library.py`）先 `sys.path.insert(0, str(Path(__file__).resolve().parent))`，导入 `_env` 与 `_exclusions`；新增可选参数 `--exclude-file`（优先于 `.env` 的 `IPOD_EXCLUDED_FILE`）；未配置时行为不变；配置后在 `read_order()` 与 `match()` 之间过滤命中 `Want` 条目（同时打印过滤数量；全部被排除时正常输出空提示并返回 `0` 而非误报格式错误）；保留既有 `匹配报告.csv` 输出不变。

### Phase 2: 半自动同步主脚本与测试

#### 3. [`scripts/iopenpod_sync.py`](../../scripts/iopenpod_sync.py) (Create)
*   **Type / Scope**: Python 3.13 CLI 主脚本（标准库 + `_env` + `_exclusions` + `ipod_nano_prep.find_exe` + `psutil` + 延迟导入 `pythonnet`）。
*   **Proposed Changes**:
    *   集中维护 `AUTOMATION_IDS`（对应上表 22 行实测 ID，涵盖 `playlistMatchDialog`、`syncExecutionPage`、`syncResultView`）与窗口白名单；定义 `UnexpectedModalError`、`UiContractError`。
    *   数据结构：`PreflightResult`（含工具检查结果、可移动盘符、`library_dir`、活跃/额外 `.m3u8` 列表、硬错误、告警）、`ReviewGroupSummary`、`PlaylistSyncRow`（`host_playlist`、`on_ipod`、`changes`）、`SyncReviewSnapshot`（含 `used_text`、`net_text`、`net_bytes`、`remaining_text`、`page_meta`、`groups`、`playlists_checked`、`playlists_detail`、`playlist_rows`、`review_summary`、`execute_label`、`filters_active`）。
    *   纯逻辑：`handoff_to_human(...)`、`parse_net_bytes(text)`、`parse_group_selected(text)`、`validate_m3u8_files(...)`、`evaluate_review_risks(snapshot, max_net_bytes)`（返回结构化风险码列表 `RISK_DELETE` / `RISK_NET` / `RISK_PLAYLIST_OFF`）、`required_confirm_token(risk_codes)`、`check_confirmation(user_input, expected_token)`。
    *   UIA 适配层 `UiaClient`（支持以 fake 对象注入测试）：`attach_or_launch()`、`assert_no_unexpected_modal()`、`find_by_id_suffix()`、`find_all_by_id_suffix()`、`read_text()`、`read_toggle_state()`、`invoke_button()`、`read_device_summary()`、`verify_single_source_folder()`、`advance_to_review()`、`read_review_snapshot()`、`execute_and_wait()`（完成后以 B2 实测谓词收口）、`probe_current_screen()`（分阶段只读检测当前页面 ID）。
    *   顶层编排函数 `run_sync(config, ui, input_fn=input, out_fn=print) -> int`：执行 Step (1)→(5)，在用户确认后立即重调 `read_review_snapshot()` 与 `assert_no_unexpected_modal()` 完成 TOCTOU 复读比对。
    *   CLI 参数：`--library`、`--exe`、`--drive`（可选，规范化 `F` / `F:` / `F:\`）、`--exclude-file`、`--max-net-gib`（默认 `1.0`）、`--dry-run`、`--probe`。**不包含** `--skip-preflight-warning`。

#### 4. [`.env.example`](../../.env.example) (Modify)
*   **Proposed Changes**: 在末尾补充注释项 `# IPOD_OPENPOD_EXE=`、`# IPOD_EXPECTED_M3U8=`、`# IPOD_EXCLUDED_FILE=`（与 `IPOD_LIBRARY_DIR` 配合使用，不硬编码本机路径）。

#### 5. [`tests/test_iopenpod_sync.py`](../../tests/test_iopenpod_sync.py) (Create)
*   **Type / Scope**: Python `unittest` 测试（复用 [`tests/test_toolchain.py`](../../tests/test_toolchain.py) 的 `sys.path` 约定、`quiet()` 与 `make_mp3()`）。
*   **覆盖用例**：`parse_net_bytes` 单位/符号/异常；`parse_group_selected` 解析与失败报错；共享 `_exclusions` 双侧归一化（含 `(sic.)` / `_` / 反转顺序）；`validate_m3u8_files` BOM、`#EXTINF`、跳过 `_需处理\`、活跃硬阻断 vs 额外告警、0 个 `.m3u8` 告警；`evaluate_review_risks` 与确认词矩阵（含 `Net: +0 B` 高增删抵消及双风险 `CONFIRM-DELETE-AND-NET`）；`handoff_to_human` 三段格式；fake UIA 跑通 `run_sync()` 的 `--dry-run`、**TOCTOU 状态漂移拦截**、`"Refresh Library"` 文案显示、`recurseMediaFolder == Off` 拦截、未知模态弹窗 / `UiContractError` 熔断、子进程 PID 扫描；端到端测试 `netease_order.main()` `--exclude-file`（隔离本机 `.env`）。

### Phase 3: 文档同步与实机验证

#### 6. [`AGENTS.md`](../../AGENTS.md) 与 [`docs/工具集使用指南.md`](../工具集使用指南.md) (Modify)
*   **`AGENTS.md`**：
    *   L17（实际原文 `纯 Qt 图形界面，**无同步 CLI**`）补充 `已提供 scripts/iopenpod_sync.py UIA 半自动引导脚本`；
    *   L23 运行环境补充记录 `.python\python.exe` 已预装 `pythonnet`、`psutil`；
    *   L42 规则 4（实际原文 `同步必须由用户在 .\iOpenPod\iOpenPod.exe 中手动操作`）更新为允许通过 `scripts/iopenpod_sync.py` 在显式确认 + TOCTOU 二次复读后触发 `executeSync`（仍严禁直接读写 `iPod_Control` / `iTunesDB`）；
    *   新增 `scripts/_exclusions.py`、`scripts/iopenpod_sync.py` 与 `scripts/netease_order.py --exclude-file` 说明。
*   **`docs/工具集使用指南.md`**：更新 L40（`纯鼠标点选界面，没命令行`）与 L278（`它是纯图形界面`），补充 `--probe` / `--dry-run` 与三段中文交接说明。

### Verification Plan

*   **语法检查**：`<PY> -m py_compile scripts/_exclusions.py scripts/iopenpod_sync.py scripts/netease_order.py tests/test_iopenpod_sync.py`（`<PY>` 为 `.\.python\python.exe`）
*   **全量单元测试**：`<PY> -m unittest discover -s ".\tests" -v`（原有 `test_toolchain.py` 9 项 + 新增 `test_iopenpod_sync.py` 全部通过，退出码 `0`）
*   **静态安全审查（仅查代码调用/AST，排除注释与 `handoff_to_human` 提示文案）**：确认 `scripts/iopenpod_sync.py` 中不存在对 `iPod_Control` / `iTunesDB` 的文件读写调用，不存在对 `syncReviewSelectAll`、`toggleAllSyncMedia`、`syncReviewGroupCheck` 或 `Install Missing Tools` 的点击调用。
*   **实机只读集成验证（插上 iPod）**：
    1.  `<PY> scripts/iopenpod_sync.py --probe`：分阶段验证当前界面对应 `AutomationId` 命中。
    2.  `<PY> scripts/iopenpod_sync.py --dry-run`：验证前置校验 → `3  Review` 摘要输出并安全退出（退出码 `0`，不写入 iPod）。
    3.  使用临时 `--library` 目录构造含排除曲目的 `.m3u8`（**不污染主曲库**），验证退出码为 `2` 且在启动 `iOpenPod.exe` 前阻断。
*   **实机写入验证（已完成 ✅，2026-12-23）**：
    4.  已完成 B1 歌单原地覆盖验证（旧歌单名 → 新歌单名，`1 Playlist updated.`）与 B2 `4  Sync` / `4  Result` 状态采集（`Sync completed successfully`，`No warnings or errors were reported.`），结果已回填 `Resolved Decisions` 与 `AutomationId` 表。

--------------------------------------------------------------------------------

*Drafted with EGM*
