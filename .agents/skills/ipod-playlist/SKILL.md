---
name: ipod-playlist
description: 按网易云歌单顺序（txt/csv/tsv/json/m3u8）匹配本地曲库，生成按顺序排列的 .m3u8 播放列表、匹配报告及可选的文件名序号改名计划，并支持通过共享排除规则过滤永久排除曲目。当用户提到同步网易云歌单顺序、生成 m3u8、核对缺歌清单、给文件加序号前缀或配置排除曲目时使用本技能。
---

# 网易云歌单顺序与排除规则

## 核心脚本与配置

- 主脚本：`scripts/netease_order.py`
- 共享排除模块：`scripts/_exclusions.py`（与 `scripts/iopenpod_sync.py` 共用同一份归一化规则）
- `.env` 环境变量：`IPOD_LIBRARY_DIR`、`IPOD_EXCLUDED_FILE`（命令行 `--exclude-file` 优先）

## 标准执行步骤

1. **生成顺序 `.m3u8` 与匹配报告（默认最安全，不改任何音频文件）**
   ```powershell
   $PY = ".\.python\python.exe"
   & $PY .\scripts\netease_order.py `
     --order "<歌单清单.txt|csv|tsv|json|m3u8>" `
     --music "<曲库目录>" `
     --out "<输出目录>" `
     --name "偏好顺序.m3u8"
   ```
   若需显式指定排除清单，追加 `--exclude-file "<excluded.txt>"`；未传时自动读取 `.env` 中的 `IPOD_EXCLUDED_FILE`。
2. **如需靠文件名排序：先出改名预览计划（严禁跳过预览直接改名）**
   ```powershell
   & $PY .\scripts\netease_order.py --order "<歌单清单>" --music "<曲库目录>" --out "<输出目录>" --rename-prefix
   ```
   将生成的 `改名计划.csv` 关键变更展示给用户核对，**明确取得同意后**才允许执行 `--apply-rename`。
3. **仅在用户确认后真正重命名**
   ```powershell
   & $PY .\scripts\netease_order.py --order "<歌单清单>" --music "<曲库目录>" --out "<输出目录>" --apply-rename
   ```

## 常用参数与退出码

- `--threshold 0.80`：匹配置信度下限（默认 `0.80`；报告会提示 `< 0.85` 的低置信匹配供人工确认）
- `--duration-slack 2.0`：时长容差秒数（默认 `2.0` 秒）
- `--absolute`：在 `.m3u8` 中写入绝对路径（默认相对 `--out` 目录）
- **退出码**：
  - `0`：全部匹配成功（或全部被排除清单过滤）
  - `2`：存在未匹配曲目（先核对未匹配清单，再决定是否补歌或继续同步）
  - `1`：参数、路径或环境错误

## 注意事项与衔接

- 排除曲目不会写入 `.m3u8`，也不要再当作缺歌向用户报错；若项目看板或 `IPOD_EXCLUDED_FILE` 已维护永久排除规则，优先沿用。
- 若本阶段是为了后续同步到 iPod，请确保 `.m3u8` 采用 `utf-8-sig` 且音频路径均存在，完成后提示可转交 `ipod-sync` 执行 `--dry-run` 预检。
- 在对话中简洁汇报：歌单总数、排除数、匹配成功数、未匹配数、低置信匹配提醒及 `.m3u8` 路径。
