# Changelog

本项目的所有重要变更记录在此文件中。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## [Unreleased]

### Added
- **5 个场景化 AI Skill 套件**（`.agents/skills/`）：新增 `ipod-router`（总控 + `references/ipod-nano-5-spec.md`）与 `ipod-import`、`ipod-maintain`、`ipod-playlist`、`ipod-sync` 四个子技能，替代原有的单技能 `ipod-music-prep`（`595d3ba`）。
- **默认纯音乐占位歌词**：`ipod_nano_prep.py` 与 `embed_lyrics.py` 在无外部 `.lrc` 且无内嵌歌词（或清洗后无正文）时，默认写入占位句 `纯音乐，请欣赏`（传 `--lyrics-placeholder ""` 可关闭）（`69ef375`）。
- **iOpenPod 半自动同步与排除规则**（`c647105`）：
  - 新增 `scripts/iopenpod_sync.py`（基于 Windows UI Automation），支持 `--probe`、`--dry-run`、前置校验、`3  Review` 摘要汇总、显式确认 + TOCTOU 二次复读及三段中文人工接管。
  - 新增 `scripts/_exclusions.py` 共享排除曲目匹配模块，`netease_order.py` 支持 `--exclude-file` / `IPOD_EXCLUDED_FILE`。
  - 新增 `docs/designs/iopenpod_sync_automation.md` 与 `docs/工具集使用指南.md`。
  - 新增 `tests/test_iopenpod_sync.py` 单元测试。
- **双语 README 与 MIT 许可证**：新增 `README.en.md` 与 `LICENSE`，重写 `README.md`（`2ec4f21`、`1292cc8`）。

### Changed
- 将主力预处理脚本 `ipod_nano_prep.py` 移动至 `scripts/` 目录下，统一工具入口（`595d3ba`）。
- 对齐 `README.md`、`README.en.md`、`docs/工具集使用指南.md` 与 5 个 Skill 套件及默认占位歌词说明（`a8bc249`、`1292cc8`）。

## [0.1.0] - 2026-12-17

### Added
- 初始化 Git 仓库，完成 `.env` / `.env.example` 本地路径配置与 `.gitignore` 脱敏（`571e4a3`）。
- 收录基础预处理、歌词嵌入、曲库体检、Excel 报告生成、歌单排序工具及回归测试套件。
