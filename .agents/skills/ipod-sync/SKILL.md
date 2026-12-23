---
name: ipod-sync
description: 通过 Windows UI Automation 脚本（scripts/iopenpod_sync.py）或 iOpenPod.exe 半自动安全同步曲库到 iPod nano 5。涵盖控件兼容性 --probe、前置体检与 3  Review 摘要 --dry-run、Net 体积与变更分组核对、显式确认与 TOCTOU 二次复读、异常三段中文人工接管、Media Tools 报错处理以及数据库备份回滚。当用户要往 iPod 同步/导歌、核对同步风险或处理 iOpenPod 报错时使用本技能。
---

# iOpenPod 半自动安全同步

## 核心工具与配置

- 引导脚本：`scripts/iopenpod_sync.py`（基于 Windows UIA：`pythonnet` + `WPF\UIAutomationClient.dll`）
- 图形主体：`iOpenPod\iOpenPod.exe`（v2.1.4，**无同步 CLI**，唯一合法的 iPod 写入入口）
- 共享排除校验：`scripts/_exclusions.py`
- `.env` 配置：`IPOD_LIBRARY_DIR`、`IPOD_OPENPOD_EXE`、`IPOD_EXPECTED_M3U8`、`IPOD_EXCLUDED_FILE`

## 标准执行顺序（严禁跳步）

```powershell
$PY = ".\.python\python.exe"

# 1) 可选/升级后首跑：只读检查当前 iOpenPod 页面的 AutomationId 兼容性
& $PY .\scripts\iopenpod_sync.py --probe

# 2) 前置体检 + 推进到 3  Review 输出摘要（不点击写入）
& $PY .\scripts\iopenpod_sync.py --dry-run

# 3) 确认摘要无误后正式引导同步（需用户输入确认词，脚本二次复读防 TOCTOU 后才点 executeSync）
& $PY .\scripts\iopenpod_sync.py
```

常用覆盖参数：`--library "<曲库目录>"`、`--exe "<iOpenPod.exe>"`、`--drive F`、`--exclude-file "<excluded.txt>"`、`--max-net-gib 1.0`（Net 异常告警阈值，默认 `1.0` GiB）。

## 强制安全闸门

1. **绝不替用户盲目放行写入**：正式同步必须在 `3  Review` 摘要经核对、且用户完整输入脚本要求的确认词后触发；脚本在点击 `executeSync` 前会执行 **TOCTOU 二次复读**，若期间预览状态发生任何变化或筛选/搜索框非空，会立刻熔断拦截。
2. **红线：必看 `Net` 数值与变更分组**  
   - 正常：`Net` ≈ 本次新增歌曲体积。  
   - 危险：`Net` 接近整库大小（判重失效）或超出预期阈值 → **立即停止，不要执行 Sync**。
3. **退出码**：`0` = 成功完成（或 `--dry-run`/`--probe` 通过）；`3` = 用户取消未写入；`1` = 前置校验失败、异常弹窗、TOCTOU 拦截或结果页警告/失败。

## 异常处理与回滚

- **脚本触发三段中文人工接管时**：遵循提示不要强杀进程、不要直接拔盘；先查看 iOpenPod 界面状态、弹窗或 `Technical details`。
- **Media Tools 报错（`Install Missing Tools` 失败 / `exit -1978335189`）**：不要再点安装！`ffmpeg` / `ffprobe` / `fpcalc` 已在 WinGet 包目录，直接重启 `iOpenPod.exe`（或手动在 `设置 → Media Tools` 指定路径）。
- **同步翻车回滚**：彻底关闭 `iOpenPod.exe`，将本地 `ipod_db_backup_*/` 中的原始备份文件复制回 iPod 盘符的 `iPod_Control\iTunes\`。

## 绝对红线

- 绝不直接读写 iPod 盘符下的 `iPod_Control` / `iTunesDB`。
- 绝不删除、覆盖或忽略本地 `ipod_db_backup_*/` 救命备份快照。
- 绝不自动勾选删除项或绕过确认词 / TOCTOU 二次复读。
