#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""iopenpod_sync.py — 基于 Windows UI Automation 的 iOpenPod 单目录一次对齐半自动同步脚本。

仅通过已预装的 pythonnet + 系统 WPF UIAutomationClient.dll 读取与受控操作 iOpenPod.exe v2.1.4，
严禁直接访问 iPod 数据库，严禁自动勾选删除项或跳过人工确认闸门。
"""

from __future__ import annotations

import argparse
import ctypes
import math
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

_SCRIPTS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPTS_DIR.parent
_SKILL_SCRIPTS = _REPO_ROOT / ".agents" / "skills" / "ipod-music-prep" / "scripts"
for _p in (str(_SCRIPTS_DIR), str(_SKILL_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _env import REPO_ROOT, env_path, load_env  # noqa: E402
from _exclusions import ExclusionRule, load_exclusions, matches_exclusion  # noqa: E402
from ipod_nano_prep import find_exe  # noqa: E402

try:
    import psutil
except ImportError:
    psutil = None  # type: ignore[assignment]

SKIP_DIRS = {"_需处理", "_解码中"}
ALLOWED_WINDOW_IDS = frozenset({
    "QApplication.MainWindow",
    "QApplication.mediaFoldersDialog",
    "QApplication.playlistMatchDialog",
})
WPF_DIR = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\WPF")

AUTOMATION_IDS: dict[str, str] = {
    # 主窗口与侧栏
    "main_window": "QApplication.MainWindow",
    "device_name": "deviceCard.deviceName",
    "device_model": "deviceCard.deviceModel",
    "device_summary": "deviceCard.deviceSummary",
    "device_metric": "deviceCard.deviceMetricValue",
    "device_database": "deviceCard.deviceDatabaseValue",
    "sync_with_host": "appSidebar.syncWithHost",
    "playlist_section": "playlistSidebar.playlistSectionToggle",
    # 1 Sources (mediaFoldersDialog)
    "media_folders_dialog": "QApplication.mediaFoldersDialog",
    "media_folder_row": "mediaFolderRow",
    "media_folder_path": "mediaFolderRow.mediaFolderPath",
    "media_folder_settings_btn": "mediaFolderRow.mediaFolderSettingsButton",
    "scan_audio": "mediaFolderSettings.scanAudio",
    "scan_playlists": "mediaFolderSettings.scanPlaylists",
    "recurse_folder": "mediaFolderSettings.recurseMediaFolder",
    "sync_media_folders": "QDialogButtonBox.syncMediaFolders",
    # 2 Select Media
    "sync_selection_page": "syncSelectionPage",
    "storage_device": "syncStorageBar.syncStorageDevice",
    "storage_title": "syncStorageBar.syncStorageTitle",
    "storage_current": "syncStorageBar.syncStorageCurrent",
    "storage_delta": "syncStorageBar.syncStorageDelta",
    "storage_remaining": "syncStorageBar.syncStorageRemaining",
    "review_sync_selection": "syncWorkspaceFooter.reviewSyncSelection",
    # 3 Review
    "sync_review_page": "syncReviewPage",
    "page_meta": "pageHeader.pageMeta",
    "action_filter": "syncPlanActionFilter",
    "media_filter": "syncPlanMediaFilter",
    "plan_search": "syncPlanSearch",
    "sync_review_groups": "syncReviewGroups",
    "sync_review_group": "syncReviewGroup",
    "group_title": "syncReviewGroupTitle",
    "group_selected": "syncReviewGroupSelected",
    "reconcile_playlists": "syncPlaylistReview.reconcileSyncPlaylists",
    "playlist_review_detail": "syncPlaylistReviewDetail",
    "playlist_review_changes": "PlaylistSyncReview.syncPlaylistReviewChanges",
    "sync_review_summary": "syncReviewSummary",
    "execute_sync": "syncWorkspaceFooter.executeSync",
    # 3 Review 弹窗：歌单匹配
    "playlist_match_dialog": "QApplication.playlistMatchDialog",
    "playlist_match_title": "playlistMatchDialog.dialogTitle",
    "playlist_match_search": "playlistMatchDialog.playlistMatchSearch",
    "playlist_sync_targets": "playlistMatchDialog.playlistSyncTargets",
    # 4 Sync 执行中
    "sync_execution_page": "syncExecutionPage",
    "sync_execution_title": "syncExecutionTitle",
    "sync_execution_stage": "syncExecutionStage",
    "sync_execution_stage_summary": "syncExecutionStageSummary",
    "sync_execution_detail": "syncExecutionDetail",
    # 4 Result 完成
    "sync_result_view": "syncResultView",
    "sync_result_title": "syncResultTitle",
    "sync_result_summary": "syncResultSummary",
    "sync_result_no_issues": "syncResultNoIssues",
    "finish_sync_execution": "finishSyncExecution",
    # 全局状态栏
    "status_bar": "QApplication.MainWindow.appStatusBar",
    "active_statuses": "appStatusBar.activeStatusesButton",
}

PROBE_GROUPS: dict[str, tuple[str, ...]] = {
    "main": (
        "main_window", "device_name", "device_model", "device_summary",
        "device_metric", "device_database", "sync_with_host", "playlist_section",
        "status_bar", "active_statuses",
    ),
    "sources": (
        "media_folders_dialog", "media_folder_row", "media_folder_path",
        "media_folder_settings_btn", "sync_media_folders",
    ),
    "select": (
        "sync_selection_page", "storage_device", "storage_current",
        "storage_delta", "storage_remaining", "review_sync_selection",
        "status_bar", "active_statuses",
    ),
    "review": (
        "sync_review_page", "storage_current", "storage_delta", "storage_remaining",
        "page_meta", "reconcile_playlists",
        "playlist_review_detail", "sync_review_summary", "execute_sync",
        "status_bar",
    ),
    "playlist_match": (
        "playlist_match_dialog", "playlist_match_title",
        "playlist_match_search", "playlist_sync_targets",
    ),
    "executing": (
        "sync_execution_page", "sync_execution_title", "sync_execution_stage",
        "sync_execution_stage_summary", "sync_execution_detail", "status_bar",
    ),
    "result": (
        "sync_result_view", "sync_result_title", "sync_result_summary",
        "finish_sync_execution", "status_bar",
    ),
}

_UNIT_MULT: dict[str, int] = {
    "B": 1,
    "KB": 1000,
    "KIB": 1024,
    "MB": 1000**2,
    "MIB": 1024**2,
    "GB": 1000**3,
    "GIB": 1024**3,
}
_NET_RE = re.compile(r"^\s*(?:Net\s*:\s*)?([+\-\u2212])?\s*(\d+(?:\.\d+)?)\s*(B|KiB|kB|KB|MiB|MB|GiB|GB)\s*$", re.I)
_GROUP_SELECTED_RE = re.compile(r"(\d+)\s+of\s+(\d+)\s+selected", re.I)
_PAGE_META_RE = re.compile(r"(\d+)\s+of\s+(\d+)\s+media changes? selected", re.I)
_ACTIVE_STATUS_RE = re.compile(r"Active statuses\s*\((\d+)\)", re.I)
_DEFAULT_FILTER_VALUES = frozenset({"", "all actions", "all media", "all"})


class UnexpectedModalError(RuntimeError):
    """检测到不在白名单内的阻塞弹窗。"""


class UiContractError(RuntimeError):
    """关键 UIA 控件缺失、禁用、文本格式不符或超时。"""


@dataclass
class SyncConfig:
    library_dir: Path
    exe_path: Path
    drive_hint: str | None = None
    expected_m3u8: list[str] = field(default_factory=list)
    exclude_file: Path | None = None
    max_net_bytes: int = 1024**3
    dry_run: bool = False
    probe: bool = False


@dataclass
class PreflightResult:
    tools: dict[str, str]
    removable_drives: list[str]
    library_dir: Path
    active_m3u8: list[Path]
    extra_m3u8: list[Path]
    errors: list[str]
    warnings: list[str]


@dataclass(frozen=True)
class ReviewGroupSummary:
    title: str
    selected: int
    total: int


@dataclass(frozen=True)
class PlaylistSyncRow:
    host_playlist: str
    on_ipod: str
    changes: str


@dataclass
class SyncReviewSnapshot:
    device_name: str
    device_model: str
    track_summary: str
    used_text: str
    net_text: str
    net_bytes: int | None
    remaining_text: str
    page_meta: str
    groups: list[ReviewGroupSummary]
    playlists_checked: bool | None
    playlists_detail: str
    playlist_rows: list[PlaylistSyncRow]
    review_summary: str
    execute_label: str
    filters_active: bool = False


# ---------------------------------------------------------------- 纯逻辑工具

def handoff_to_human(
    situation: str,
    reason: str,
    next_steps: list[str],
    tech_detail: str = "",
    out_fn: Callable[[str], None] = print,
) -> None:
    """统一按三段通俗中文交接人工，技术标识仅放末尾单行。"""
    out_fn(f"\n【现在的情况】{situation}")
    out_fn(f"【为什么停下】{reason}")
    out_fn("【你接下来怎么做】")
    for idx, step in enumerate(next_steps, 1):
        out_fn(f"  {idx}. {step}")
    if tech_detail:
        out_fn(f"[排查信息] {tech_detail}")


def normalize_win_path(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def normalize_drive_hint(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().replace("/", "\\")
    if not s:
        return None
    if len(s) == 1 and s.isalpha():
        return f"{s.upper()}:\\"
    if re.match(r"^[A-Za-z]:\\?$", s):
        return f"{s[0].upper()}:\\"
    return s


def resolve_default_openpod_exe(repo_root: Path) -> Path:
    """先查当前仓库根，再通过 git common-dir 兼容 git worktree 定位主仓库。"""
    cand = repo_root / "iOpenPod" / "iOpenPod.exe"
    if cand.is_file():
        return cand
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            raw_common = res.stdout.strip()
            if raw_common:
                common = Path(raw_common)
                if not common.is_absolute():
                    common = (repo_root / common).resolve()
                main_cand = common.parent / "iOpenPod" / "iOpenPod.exe"
                if main_cand.is_file():
                    return main_cand
    except (OSError, subprocess.SubprocessError):
        pass
    return cand


def parse_net_bytes(text: str) -> int | None:
    """解析 Net 文本（支持可选 Net:、+/-/\u2212、十进制/二进制单位），失败返回 None。"""
    m = _NET_RE.match(text or "")
    if not m:
        return None
    sign_str, num_str, unit_raw = m.groups()
    mult = _UNIT_MULT.get(unit_raw.upper())
    if mult is None:
        return None
    val = round(float(num_str) * mult)
    if sign_str in ("-", "\u2212"):
        val = -val
    return val


def parse_group_selected(text: str) -> tuple[int, int]:
    """解析 '0 of 534 selected'，格式不符直接抛 UiContractError。"""
    m = _GROUP_SELECTED_RE.search(text or "")
    if not m:
        raise UiContractError(f"无法解析分组选中数量：{text!r}")
    return int(m.group(1)), int(m.group(2))


def parse_page_meta_selected(text: str) -> tuple[int, int] | None:
    m = _PAGE_META_RE.search(text or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def _is_within_dir(target: Path, root: Path) -> bool:
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def _should_skip_m3u8(path: Path, root: Path) -> bool:
    try:
        rel_parts = path.relative_to(root).parts[:-1]
    except ValueError:
        return False
    return any(part in SKIP_DIRS for part in rel_parts)


def validate_m3u8_files(
    library_dir: Path,
    expected_names: list[str],
    excluded_rules: list[ExclusionRule],
) -> tuple[list[Path], list[Path], list[str], list[str]]:
    """递归校验曲库下全部 .m3u8：活跃清单错误进 errors，额外/子目录清单问题进 warnings。"""
    all_m3u8 = sorted(
        (
            p for p in library_dir.rglob("*")
            if p.is_file() and p.suffix.lower() == ".m3u8" and not _should_skip_m3u8(p, library_dir)
        ),
        key=lambda p: normalize_win_path(p),
    )

    errors: list[str] = []
    warnings: list[str] = []
    if not all_m3u8:
        warnings.append(f"曲库目录下未发现任何 .m3u8 播放列表：{library_dir}（若继续则仅同步歌曲）。")
        return [], [], errors, warnings

    expected_bare: set[str] = set()
    expected_full: set[str] = set()
    for n in expected_names:
        s = n.strip()
        if not s:
            continue
        if "\\" in s or "/" in s:
            p_exp = Path(s)
            expected_full.add(normalize_win_path(p_exp if p_exp.is_absolute() else (library_dir / p_exp)))
        else:
            expected_bare.add(s.lower())

    active_m3u8: list[Path] = []
    extra_m3u8: list[Path] = []
    if expected_bare or expected_full:
        for p in all_m3u8:
            if (
                (expected_full and normalize_win_path(p) in expected_full)
                or (p.parent.resolve() == library_dir.resolve() and p.name.lower() in expected_bare)
            ):
                active_m3u8.append(p)
            else:
                extra_m3u8.append(p)
        if not active_m3u8:
            warnings.append(f"未在曲库根目录找到期望播放列表：{', '.join(expected_names)}。")
    elif len(all_m3u8) == 1:
        active_m3u8 = [all_m3u8[0]]
    else:
        active_m3u8 = [p for p in all_m3u8 if p.parent.resolve() == library_dir.resolve()]
        extra_m3u8 = [p for p in all_m3u8 if p not in active_m3u8]
        if not active_m3u8:
            active_m3u8 = [all_m3u8[0]]
            extra_m3u8 = all_m3u8[1:]

    if len(all_m3u8) > 1 or extra_m3u8:
        listed = "、".join(str(p.relative_to(library_dir)) for p in all_m3u8)
        warnings.append(f"检测到 {len(all_m3u8)} 份 .m3u8（iOpenPod 递归扫描会一并发现）：{listed}")

    for m3u_list, is_active in ((active_m3u8, True), (extra_m3u8, False)):
        sink = errors if is_active else warnings
        tag = "活跃歌单" if is_active else "额外/子目录歌单"
        for m3u in m3u_list:
            try:
                text = m3u.read_text(encoding="utf-8-sig")
            except (UnicodeDecodeError, OSError) as exc:
                sink.append(f"[{tag}] 读取失败 {m3u.name}：{exc}")
                continue
            for lineno, raw in enumerate(text.splitlines(), 1):
                line = raw.strip()
                if not line:
                    continue
                if line.startswith("#EXTINF"):
                    hit = matches_exclusion(excluded_rules, line)
                    if hit:
                        sink.append(f"[{tag}] {m3u.name}:{lineno} 命中排除规则「{hit}」：{line}")
                    continue
                if line.startswith("#"):
                    continue
                hit = matches_exclusion(excluded_rules, line, Path(line).stem)
                if hit:
                    sink.append(f"[{tag}] {m3u.name}:{lineno} 命中排除规则「{hit}」：{line}")
                audio_path = Path(line) if Path(line).is_absolute() else (m3u.parent / line)
                if not audio_path.is_file():
                    sink.append(f"[{tag}] {m3u.name}:{lineno} 音频文件不存在：{audio_path}")
                elif not _is_within_dir(audio_path, library_dir):
                    warnings.append(f"[{tag}] {m3u.name}:{lineno} 路径超出曲库目录：{audio_path}")

    return active_m3u8, extra_m3u8, errors, warnings


def _list_removable_drives() -> list[str]:
    if psutil is None:
        return []
    return [
        part.mountpoint
        for part in psutil.disk_partitions(all=False)
        if "removable" in (part.opts or "").lower()
    ]


def run_preflight(config: SyncConfig) -> PreflightResult:
    errors: list[str] = []
    warnings: list[str] = []

    if not config.library_dir.is_dir():
        errors.append(f"曲库目录不存在：{config.library_dir}")
    if not config.exe_path.is_file():
        errors.append(f"找不到 iOpenPod.exe：{config.exe_path}（可在 .env 中设置 IPOD_OPENPOD_EXE）")

    tools = {
        "ffmpeg": find_exe("", "IPOD_FFMPEG", ("ffmpeg.exe", "ffmpeg"), ("C:/ffmpeg/bin",)),
        "ffprobe": find_exe("", "IPOD_FFPROBE", ("ffprobe.exe", "ffprobe"), ("C:/ffmpeg/bin",)),
        "fpcalc": find_exe("", "IPOD_FPCALC", ("fpcalc.exe", "fpcalc")),
    }
    for name, found in tools.items():
        if not found:
            warnings.append(f"未在 PATH 或 WinGet 中检测到 {name}，若 iOpenPod 提示缺少工具请手动指定路径（勿点 Install Missing Tools）。")

    if psutil is None:
        errors.append("当前 Python 环境缺少 psutil，无法完成设备与进程检查。")
        removable: list[str] = []
    else:
        removable = _list_removable_drives()
        if config.drive_hint:
            hint_norm = normalize_win_path(config.drive_hint)
            if not any(normalize_win_path(d) == hint_norm for d in removable):
                if not Path(config.drive_hint).exists():
                    errors.append(f"未检测到指定盘符 {config.drive_hint}，请确认 iPod 已插好并被电脑识别。")
                else:
                    warnings.append(f"盘符 {config.drive_hint} 已存在但未标记为可移动磁盘，稍后将以 iOpenPod 界面识别为准。")
        elif not removable:
            errors.append("未检测到任何可移动盘符，请先插入 iPod 再重试。")
        elif len(removable) > 1:
            warnings.append(f"检测到多个可移动盘符（{', '.join(removable)}），稍后将以 iOpenPod 当前选中的设备为准。")

    try:
        excluded_rules = load_exclusions(config.exclude_file)
    except OSError as exc:
        errors.append(str(exc))
        excluded_rules = []

    if config.library_dir.is_dir():
        active_m3u8, extra_m3u8, m3u_errs, m3u_warns = validate_m3u8_files(
            config.library_dir, config.expected_m3u8, excluded_rules
        )
        errors.extend(m3u_errs)
        warnings.extend(m3u_warns)
    else:
        active_m3u8, extra_m3u8 = [], []

    return PreflightResult(
        tools=tools,
        removable_drives=removable,
        library_dir=config.library_dir,
        active_m3u8=active_m3u8,
        extra_m3u8=extra_m3u8,
        errors=errors,
        warnings=warnings,
    )


def evaluate_review_risks(snapshot: SyncReviewSnapshot, max_net_bytes: int) -> list[str]:
    """返回去重风险码列表：RISK_DELETE / RISK_NET / RISK_NEW_PLAYLIST / RISK_PLAYLIST_OFF。"""
    codes: list[str] = []

    def add(code: str) -> None:
        if code not in codes:
            codes.append(code)

    for grp in snapshot.groups:
        if "remove" in grp.title.lower() and grp.selected > 0:
            add("RISK_DELETE")

    if snapshot.net_bytes is None or abs(snapshot.net_bytes) > max_net_bytes:
        add("RISK_NET")

    meta_parsed = parse_page_meta_selected(snapshot.page_meta)
    group_selected_sum = sum(g.selected for g in snapshot.groups)
    if meta_parsed is None:
        if snapshot.page_meta.strip():
            add("RISK_NET")
    elif group_selected_sum != meta_parsed[0]:
        add("RISK_NET")

    # shortcut: Net 为净增量，若后续实测遇到「大量增删抵消但 Net 接近 0」，在此补充高额总变更阈值
    if snapshot.net_bytes is not None and abs(snapshot.net_bytes) < 10 * 1024**2:
        has_add = any("add" in g.title.lower() and g.selected > 0 for g in snapshot.groups)
        has_remove = any("remove" in g.title.lower() and g.selected > 0 for g in snapshot.groups)
        if has_add and has_remove:
            add("RISK_NET")

    if any(row.on_ipod.strip().lower() == "create new playlist" for row in snapshot.playlist_rows):
        add("RISK_NEW_PLAYLIST")

    if snapshot.playlists_checked is False:
        add("RISK_PLAYLIST_OFF")

    return codes


def required_confirm_token(risk_codes: list[str]) -> str:
    has_del = "RISK_DELETE" in risk_codes
    has_net = "RISK_NET" in risk_codes
    if has_del and has_net:
        return "CONFIRM-DELETE-AND-NET"
    if has_del:
        return "CONFIRM-DELETE"
    if has_net:
        return "CONFIRM-NET"
    return "SYNC"


def check_confirmation(user_input: str, expected_token: str) -> bool:
    return bool(expected_token) and (user_input or "").strip().upper() == expected_token.upper()


def parse_playlist_rows(cells: list[str]) -> list[PlaylistSyncRow]:
    if len(cells) % 3 != 0:
        raise UiContractError(f"歌单同步表单元格数量不是 3 的倍数（{len(cells)}），界面列结构可能已变化。")
    return [
        PlaylistSyncRow(host_playlist=cells[i], on_ipod=cells[i + 1], changes=cells[i + 2])
        for i in range(0, len(cells), 3)
    ]


def is_filter_value_active(key: str, raw_value: str) -> bool:
    val = (raw_value or "").strip().lower()
    if key == "plan_search":
        return bool(val) and val != "search the sync plan"
    return val not in _DEFAULT_FILTER_VALUES and not val.startswith("filter ")


def snapshots_match_for_toctou(before: SyncReviewSnapshot, after: SyncReviewSnapshot) -> list[str]:
    """比较确认前与确认后的快照，返回所有发生漂移的字段说明。"""
    diffs: list[str] = []
    if before.net_text != after.net_text:
        diffs.append(f"Net：{before.net_text!r} → {after.net_text!r}")
    if before.page_meta != after.page_meta:
        diffs.append(f"变更总览：{before.page_meta!r} → {after.page_meta!r}")
    if before.groups != after.groups:
        diffs.append(f"变更分组：{before.groups} → {after.groups}")
    if before.playlists_checked != after.playlists_checked:
        diffs.append(f"Sync Playlists 开关：{before.playlists_checked} → {after.playlists_checked}")
    if before.playlist_rows != after.playlist_rows:
        diffs.append(f"歌单匹配表：{before.playlist_rows} → {after.playlist_rows}")
    if before.execute_label != after.execute_label:
        diffs.append(f"执行按钮文案：{before.execute_label!r} → {after.execute_label!r}")
    if before.filters_active != after.filters_active:
        diffs.append(f"筛选/搜索状态：{before.filters_active} → {after.filters_active}")
    return diffs


# ---------------------------------------------------------------- UIA 适配层

class UiaClient:
    """延迟加载 pythonnet + 系统 WPF UIAutomationClient.dll 的最小安全封装。"""

    def __init__(self) -> None:
        if not WPF_DIR.is_dir():
            raise UiContractError(f"找不到 64 位 .NET Framework WPF 目录：{WPF_DIR}")
        ctypes.windll.ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED (STA)
        import clr  # 延迟导入以便纯逻辑单测无需 .NET

        clr.AddReference(str(WPF_DIR / "UIAutomationClient.dll"))
        clr.AddReference(str(WPF_DIR / "UIAutomationTypes.dll"))
        from System.Windows.Automation import (  # type: ignore[import-not-found]
            AutomationElement,
            ControlType,
            InvokePattern,
            PropertyCondition,
            TogglePattern,
            ToggleState,
            TreeScope,
            ValuePattern,
        )

        self._AE = AutomationElement
        self._ControlType = ControlType
        self._InvokePattern = InvokePattern
        self._PropertyCondition = PropertyCondition
        self._TogglePattern = TogglePattern
        self._ToggleState = ToggleState
        self._TreeScope = TreeScope
        self._ValuePattern = ValuePattern
        self.pids: set[int] = set()

    def _safe_str(self, fn: Callable[[], Any]) -> str:
        try:
            v = fn()
            return "" if v is None else str(v)
        except Exception:
            return ""

    def _collect_pids(self, exe_path: Path | None = None) -> set[int]:
        if psutil is None:
            return set()
        target_norm = normalize_win_path(exe_path) if exe_path else ""
        pids: set[int] = set()
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                name = (proc.info.get("name") or "").lower()
                p_exe = proc.info.get("exe") or ""
                if target_norm and p_exe and normalize_win_path(p_exe) == target_norm:
                    pids.add(int(proc.info["pid"]))
                elif "iopenpod" in name:
                    pids.add(int(proc.info["pid"]))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return pids

    def _find_main_windows(self, pids: set[int]) -> list[Any]:
        root = self._AE.RootElement
        cond = self._PropertyCondition(self._AE.ControlTypeProperty, self._ControlType.Window)
        found: list[Any] = []
        children = root.FindAll(self._TreeScope.Children, cond)
        for i in range(children.Count):
            el = children[i]
            try:
                pid = int(el.Current.ProcessId)
            except Exception:
                continue
            aid = self._safe_str(lambda: el.Current.AutomationId)
            if pid in pids or aid == AUTOMATION_IDS["main_window"]:
                found.append(el)
        return found

    def attach_or_launch(self, exe_path: Path, timeout_sec: float = 60.0) -> Any:
        self.pids = self._collect_pids(exe_path)
        wins = [w for w in self._find_main_windows(self.pids) if self._safe_str(lambda: w.Current.AutomationId) == AUTOMATION_IDS["main_window"]]
        if len(wins) > 1:
            raise UiContractError(f"检测到 {len(wins)} 个 iOpenPod 主窗口实例，请先保留唯一窗口。")
        if not wins:
            if not self.pids:
                subprocess.Popen([str(exe_path)], cwd=str(exe_path.parent))
            deadline = time.time() + timeout_sec
            while time.time() < deadline:
                self.pids = self._collect_pids(exe_path)
                wins = [
                    w for w in self._find_main_windows(self.pids)
                    if self._safe_str(lambda: w.Current.AutomationId) == AUTOMATION_IDS["main_window"]
                ]
                if wins:
                    win = wins[0]
                    try:
                        if not bool(win.Current.IsOffscreen):
                            self.find_by_id_suffix(win, AUTOMATION_IDS["sync_with_host"], timeout_sec=5.0)
                            self.pids.add(int(win.Current.ProcessId))
                            return win
                    except Exception:
                        pass
                time.sleep(1.0)
            raise UiContractError(f"等待 iOpenPod 主窗口超时（{timeout_sec:.0f}s），若软件已启动请确认与脚本权限一致（UIPI）。")
        win = wins[0]
        try:
            self.pids.add(int(win.Current.ProcessId))
        except Exception:
            pass
        return win

    def assert_no_unexpected_modal(self, main_win: Any) -> None:
        pids = set(self.pids)
        try:
            pids.add(int(main_win.Current.ProcessId))
        except Exception:
            pass
        candidates: list[Any] = list(self._find_main_windows(pids))
        cond = self._PropertyCondition(self._AE.ControlTypeProperty, self._ControlType.Window)
        try:
            sub_wins = main_win.FindAll(self._TreeScope.Children, cond)
            for i in range(sub_wins.Count):
                candidates.append(sub_wins[i])
        except Exception:
            pass
        for w in candidates:
            aid = self._safe_str(lambda: w.Current.AutomationId)
            name = self._safe_str(lambda: w.Current.Name)
            cls = self._safe_str(lambda: w.Current.ClassName)
            if aid in ALLOWED_WINDOW_IDS:
                continue
            if not aid and not name and not cls:
                continue
            raise UnexpectedModalError(f"检测到未预期弹窗：title={name!r}, id={aid!r}, class={cls!r}")

    def find_all_by_id_suffix(self, root: Any, suffix: str) -> list[Any]:
        try:
            all_els = root.FindAll(self._TreeScope.Descendants, self._PropertyCondition(self._AE.IsControlElementProperty, True))
        except Exception:
            # Qt 页面切换/关闭模态框瞬间会触发 ElementNotAvailableException，交由上层轮询重试
            return []
        matched: list[Any] = []
        for i in range(all_els.Count):
            try:
                el = all_els[i]
                aid = self._safe_str(lambda: el.Current.AutomationId)
            except Exception:
                continue
            if aid == suffix or aid.endswith("." + suffix):
                matched.append(el)
        return matched

    def find_by_id_suffix(self, root: Any, suffix: str, timeout_sec: float = 10.0) -> Any:
        deadline = time.time() + timeout_sec
        while True:
            items = self.find_all_by_id_suffix(root, suffix)
            if items:
                return items[0]
            if time.time() >= deadline:
                raise UiContractError(f"超时未找到控件：{suffix}")
            time.sleep(0.5)

    def read_text(self, el: Any) -> str:
        name = self._safe_str(lambda: el.Current.Name)
        if name:
            return name
        try:
            vp = el.GetCurrentPattern(self._ValuePattern.Pattern)
            return str(vp.Current.Value or "")
        except Exception:
            return ""

    def read_value(self, el: Any) -> str:
        """筛选/搜索框优先读 ValuePattern.Value（避免只读到占位 Name）。"""
        try:
            vp = el.GetCurrentPattern(self._ValuePattern.Pattern)
            return str(vp.Current.Value or "")
        except Exception:
            return self.read_text(el)

    def read_toggle_state(self, el: Any) -> bool | None:
        try:
            tp = el.GetCurrentPattern(self._TogglePattern.Pattern)
        except Exception as exc:
            raise UiContractError(f"控件不支持 TogglePattern：{self._safe_str(lambda: el.Current.AutomationId)} ({exc})")
        state = tp.Current.ToggleState
        if state == self._ToggleState.On:
            return True
        if state == self._ToggleState.Off:
            return False
        return None

    def invoke_button(self, el: Any) -> None:
        try:
            enabled = bool(el.Current.IsEnabled)
        except Exception:
            enabled = False
        if not enabled:
            raise UiContractError(f"按钮当前处于禁用状态：{self._safe_str(lambda: el.Current.Name)!r}")
        try:
            ip = el.GetCurrentPattern(self._InvokePattern.Pattern)
            ip.Invoke()
        except Exception:
            try:
                tp = el.GetCurrentPattern(self._TogglePattern.Pattern)
                tp.Toggle()
            except Exception as exc:
                raise UiContractError(f"无法触发控件点击：{self._safe_str(lambda: el.Current.AutomationId)} ({exc})")

    def open_media_folders_dialog(self, main_win: Any) -> Any:
        self.assert_no_unexpected_modal(main_win)
        sync_btn = self.find_by_id_suffix(main_win, AUTOMATION_IDS["sync_with_host"])
        self.invoke_button(sync_btn)
        return self.find_by_id_suffix(main_win, AUTOMATION_IDS["media_folders_dialog"], timeout_sec=10.0)

    def verify_single_source_folder(self, dialog: Any, expected_dir: Path) -> tuple[bool, str]:
        rows = self.find_all_by_id_suffix(dialog, AUTOMATION_IDS["media_folder_row"])
        if len(rows) != 1:
            return False, f"当前源目录数量为 {len(rows)} 个（设计要求仅保留 1 个：{expected_dir}）。"
        path_text = self.read_text(self.find_by_id_suffix(rows[0], AUTOMATION_IDS["media_folder_path"]))
        if normalize_win_path(path_text) != normalize_win_path(expected_dir):
            return False, f"当前源目录是 {path_text}，不是配置的主曲库 {expected_dir}。"
        settings_btn = self.find_by_id_suffix(rows[0], AUTOMATION_IDS["media_folder_settings_btn"])
        if self.read_toggle_state(settings_btn) is False:
            self.invoke_button(settings_btn)
            time.sleep(0.3)
        for key, label in (
            ("scan_audio", "Audio"),
            ("scan_playlists", "Playlists"),
            ("recurse_folder", "Recurse into subfolders"),
        ):
            box = self.find_by_id_suffix(rows[0], AUTOMATION_IDS[key], timeout_sec=5.0)
            if self.read_toggle_state(box) is not True:
                return False, f"源目录设置中的「{label}」未开启。"
        return True, path_text

    def advance_to_review(self, main_win: Any, scan_timeout_sec: float = 180.0) -> None:
        dialog = self.find_by_id_suffix(main_win, AUTOMATION_IDS["media_folders_dialog"], timeout_sec=5.0)
        self.invoke_button(self.find_by_id_suffix(dialog, AUTOMATION_IDS["sync_media_folders"]))
        sel_page = self.find_by_id_suffix(main_win, AUTOMATION_IDS["sync_selection_page"], timeout_sec=30.0)

        deadline = time.time() + scan_timeout_sec
        last_sig: tuple[str, bool] | None = None
        stable = 0
        while time.time() < deadline:
            self.assert_no_unexpected_modal(main_win)
            status_btn = self.find_by_id_suffix(main_win, AUTOMATION_IDS["active_statuses"], timeout_sec=5.0)
            m = _ACTIVE_STATUS_RE.search(self.read_text(status_btn))
            active_cnt = int(m.group(1)) if m else -1
            delta_txt = self.read_text(self.find_by_id_suffix(main_win, AUTOMATION_IDS["storage_delta"], timeout_sec=5.0))
            rev_btn = self.find_by_id_suffix(main_win, AUTOMATION_IDS["review_sync_selection"], timeout_sec=5.0)
            rev_enabled = bool(rev_btn.Current.IsEnabled)
            sig = (delta_txt, rev_enabled)
            if active_cnt == 0 and rev_enabled:
                stable = stable + 1 if sig == last_sig else 1
                last_sig = sig
                if stable >= 2:
                    self.invoke_button(rev_btn)
                    self.find_by_id_suffix(main_win, AUTOMATION_IDS["sync_review_page"], timeout_sec=30.0)
                    return
            else:
                stable = 0
                last_sig = sig
            time.sleep(1.0)
        raise UiContractError(f"等待扫描进入 2  Select Media 稳定状态超时（{scan_timeout_sec:.0f}s）。")

    def _read_playlist_rows(self, review_page: Any) -> list[PlaylistSyncRow]:
        tables = self.find_all_by_id_suffix(review_page, AUTOMATION_IDS["playlist_review_changes"])
        if not tables:
            return []
        table = tables[0]
        cond = self._PropertyCondition(self._AE.ControlTypeProperty, self._ControlType.DataItem)
        items = table.FindAll(self._TreeScope.Descendants, cond)
        return parse_playlist_rows([self.read_text(items[i]) for i in range(items.Count)])

    def read_review_snapshot(self, main_win: Any) -> SyncReviewSnapshot:
        self.assert_no_unexpected_modal(main_win)
        review_page = self.find_by_id_suffix(main_win, AUTOMATION_IDS["sync_review_page"], timeout_sec=10.0)
        # syncWorkspace 下左侧栏 deviceCard 被隐藏，设备名改读顶栏 syncStorageBar.syncStorageDevice
        dev_name_els = self.find_all_by_id_suffix(main_win, AUTOMATION_IDS["storage_device"])
        dev_name = self.read_text(dev_name_els[0]) if dev_name_els else ""
        dev_model_els = self.find_all_by_id_suffix(main_win, AUTOMATION_IDS["device_model"])
        dev_model = self.read_text(dev_model_els[0]) if dev_model_els else ""
        dev_sum_els = self.find_all_by_id_suffix(main_win, AUTOMATION_IDS["device_summary"])
        track_sum = self.read_text(dev_sum_els[0]) if dev_sum_els else ""
        used_text = self.read_text(self.find_by_id_suffix(main_win, AUTOMATION_IDS["storage_current"]))
        net_text = self.read_text(self.find_by_id_suffix(main_win, AUTOMATION_IDS["storage_delta"]))
        remaining_text = self.read_text(self.find_by_id_suffix(main_win, AUTOMATION_IDS["storage_remaining"]))
        page_meta = self.read_text(self.find_by_id_suffix(review_page, AUTOMATION_IDS["page_meta"]))

        # 无媒体变更时 iOpenPod 不会渲染 syncReviewGroups；若 pageMeta 显示 >0 项，后续对账仍会触发 RISK_NET
        groups_roots = self.find_all_by_id_suffix(review_page, AUTOMATION_IDS["sync_review_groups"])
        groups: list[ReviewGroupSummary] = []
        if groups_roots:
            for grp in self.find_all_by_id_suffix(groups_roots[0], AUTOMATION_IDS["sync_review_group"]):
                title = self.read_text(self.find_by_id_suffix(grp, AUTOMATION_IDS["group_title"], timeout_sec=3.0))
                sel_txt = self.read_text(self.find_by_id_suffix(grp, AUTOMATION_IDS["group_selected"], timeout_sec=3.0))
                sel, total = parse_group_selected(sel_txt)
                groups.append(ReviewGroupSummary(title=title, selected=sel, total=total))

        pl_box = self.find_by_id_suffix(review_page, AUTOMATION_IDS["reconcile_playlists"])
        pl_checked = self.read_toggle_state(pl_box)
        pl_detail = self.read_text(self.find_by_id_suffix(review_page, AUTOMATION_IDS["playlist_review_detail"]))
        pl_rows = self._read_playlist_rows(review_page)
        summary = self.read_text(self.find_by_id_suffix(review_page, AUTOMATION_IDS["sync_review_summary"]))
        exec_btn = self.find_by_id_suffix(review_page, AUTOMATION_IDS["execute_sync"])
        exec_label = self.read_text(exec_btn)

        filters_active = False
        for key in ("action_filter", "media_filter", "plan_search"):
            found = self.find_all_by_id_suffix(review_page, AUTOMATION_IDS[key])
            if found and is_filter_value_active(key, self.read_value(found[0])):
                filters_active = True

        return SyncReviewSnapshot(
            device_name=dev_name,
            device_model=dev_model,
            track_summary=track_sum,
            used_text=used_text,
            net_text=net_text,
            net_bytes=parse_net_bytes(net_text),
            remaining_text=remaining_text,
            page_meta=page_meta,
            groups=groups,
            playlists_checked=pl_checked,
            playlists_detail=pl_detail,
            playlist_rows=pl_rows,
            review_summary=summary,
            execute_label=exec_label,
            filters_active=filters_active,
        )

    def execute_and_wait(self, main_win: Any, timeout_sec: float = 600.0) -> tuple[bool, str, str]:
        review_page = self.find_by_id_suffix(main_win, AUTOMATION_IDS["sync_review_page"], timeout_sec=5.0)
        self.invoke_button(self.find_by_id_suffix(review_page, AUTOMATION_IDS["execute_sync"]))
        deadline = time.time() + timeout_sec
        warned_modals: set[str] = set()
        while time.time() < deadline:
            res_views = self.find_all_by_id_suffix(main_win, AUTOMATION_IDS["sync_result_view"])
            if res_views:
                rv = res_views[0]
                title = self.read_text(self.find_by_id_suffix(rv, AUTOMATION_IDS["sync_result_title"], timeout_sec=5.0))
                summaries = self.find_all_by_id_suffix(rv, AUTOMATION_IDS["sync_result_summary"])
                summary = self.read_text(summaries[0]) if summaries else ""
                no_issues = bool(self.find_all_by_id_suffix(rv, AUTOMATION_IDS["sync_result_no_issues"]))
                ok = title.strip() == "Sync completed successfully" and no_issues
                return ok, title, summary
            try:
                self.assert_no_unexpected_modal(main_win)
            except UnexpectedModalError as exc:
                msg = str(exc)
                if msg not in warned_modals:
                    warned_modals.add(msg)
                    handoff_to_human(
                        "同步执行期间出现了未预期的提示弹窗。",
                        "为防止中断写入，脚本不会强杀进程或代点弹窗。",
                        ["请勿直接拔盘；先查看 iOpenPod 弹出的提示并手动处理，脚本会继续等待结果页。"],
                        tech_detail=msg,
                    )
            time.sleep(1.0)
        raise UiContractError(f"同步执行等待超过 {timeout_sec:.0f}s 仍未看到结果页（请勿拔盘，直接查看 iOpenPod 进度）。")

    def probe_current_screen(self, exe_path: Path, out_fn: Callable[[str], None] = print) -> int:
        pids = self._collect_pids(exe_path)
        wins = [w for w in self._find_main_windows(pids) if self._safe_str(lambda: w.Current.AutomationId) == AUTOMATION_IDS["main_window"]]
        if not wins:
            handoff_to_human(
                "当前没有检测到运行中的 iOpenPod 窗口。",
                "--probe 只做只读体检，不会自动拉起软件。",
                ["先双击打开 iOpenPod.exe，进入你想检查的页面后再重跑 --probe。"],
                out_fn=out_fn,
            )
            return 1
        win = wins[0]
        active_stages = ["main"]
        for stage, marker in (
            ("playlist_match", "playlist_match_dialog"),
            ("sources", "media_folders_dialog"),
            ("result", "sync_result_view"),
            ("executing", "sync_execution_page"),
            ("review", "sync_review_page"),
            ("select", "sync_selection_page"),
        ):
            if self.find_all_by_id_suffix(win, AUTOMATION_IDS[marker]):
                active_stages = [stage]
                break

        missing: list[str] = []
        out_fn(f"当前识别页面：{active_stages[0]}")
        win_aid = self._safe_str(lambda: win.Current.AutomationId)
        for stage, keys in PROBE_GROUPS.items():
            if stage not in active_stages:
                out_fn(f"  [{stage}] not-on-current-page")
                continue
            for key in keys:
                suffix = AUTOMATION_IDS[key]
                hit = (win_aid == suffix or win_aid.endswith("." + suffix)) or bool(self.find_all_by_id_suffix(win, suffix))
                out_fn(f"  [{'PASS' if hit else 'FAIL'}] {key} -> {suffix}")
                if not hit:
                    missing.append(suffix)
        return 1 if missing else 0


# ---------------------------------------------------------------- 顶层编排

def _print_review_summary(snap: SyncReviewSnapshot, risk_codes: list[str], out_fn: Callable[[str], None]) -> None:
    out_fn("\n=== iOpenPod 同步预览摘要（3  Review） ===")
    dev_parts = " | ".join(x for x in (snap.device_name, snap.device_model, snap.track_summary) if x)
    out_fn(f"设备：{dev_parts}")
    out_fn(f"容量：{snap.used_text} | {snap.net_text} | {snap.remaining_text}")
    out_fn(f"计划：{snap.page_meta} | {snap.review_summary}")
    for grp in snap.groups:
        out_fn(f"  - {grp.title}: {grp.selected}/{grp.total}")
    out_fn(f"歌单对齐：Sync Playlists = {'On' if snap.playlists_checked else ('Off' if snap.playlists_checked is False else '未知')} | {snap.playlists_detail}")
    for row in snap.playlist_rows:
        out_fn(f"  - [{row.host_playlist}] -> [{row.on_ipod}] ({row.changes})")
    out_fn(f"执行按钮当前文案：{snap.execute_label}")
    if "RISK_DELETE" in risk_codes:
        out_fn("【警告】检测到 Remove 删除分组存在勾选项，脚本不会修改勾选，请先在界面核对！")
    if "RISK_NET" in risk_codes:
        out_fn("【警告】检测到 Net 异常、无法解析、汇总不一致或增删抵消，请仔细核对！")
    if "RISK_NEW_PLAYLIST" in risk_codes:
        out_fn("【提醒】有歌单当前为 Create new Playlist；若 iPod 已有旧歌单，请先在界面点 Change match… 匹配后再同步！")
    if "RISK_PLAYLIST_OFF" in risk_codes:
        out_fn("【提醒】当前 Sync Playlists 开关为 Off，本次不会同步 .m3u8 歌单。")


def run_sync(
    config: SyncConfig,
    ui: Any,
    input_fn: Callable[[str], str] = input,
    out_fn: Callable[[str], None] = print,
    preflight_fn: Callable[[SyncConfig], PreflightResult] = run_preflight,
) -> int:
    if config.probe:
        try:
            return int(ui.probe_current_screen(config.exe_path, out_fn=out_fn))
        except (UnexpectedModalError, UiContractError) as exc:
            handoff_to_human(
                "只读自检过程中遇到异常窗口或控件读取失败。",
                "无法确认当前界面与预期版本一致。",
                ["检查 iOpenPod 是否正常显示且权限与终端一致，处理后重试 --probe。"],
                tech_detail=str(exc),
                out_fn=out_fn,
            )
            return 1

    pf = preflight_fn(config)
    if pf.errors:
        handoff_to_human(
            "前置检查未通过，已拦截同步操作。",
            "发现以下必须先修复的问题：\n" + "\n".join(f"  - {e}" for e in pf.errors),
            ["按上面清单补齐/修复后再重新运行脚本；当前尚未操作 iOpenPod 或 iPod。"],
            out_fn=out_fn,
        )
        return 2

    if pf.warnings:
        out_fn("\n【前置告警】")
        for w in pf.warnings:
            out_fn(f"  - {w}")
        if not check_confirmation(input_fn("请核对上述告警；确认继续请键入 Y（其他输入取消）："), "Y"):
            out_fn("已取消，未操作 iOpenPod。")
            return 3

    try:
        main_win = ui.attach_or_launch(config.exe_path)
        dialog = ui.open_media_folders_dialog(main_win)
        ok, src_msg = ui.verify_single_source_folder(dialog, config.library_dir)
        if not ok:
            handoff_to_human(
                src_msg,
                "为了避免误扫旧目录或漏掉歌单/子目录歌曲，脚本不会静默修改源目录配置。",
                [
                    f"在 iOpenPod 的 Choose Media Folders 弹窗里，只保留 {config.library_dir} 一个目录；",
                    "展开 Folder settings 确认 Audio、Playlists、Recurse into subfolders 全部勾选后，再重跑脚本。",
                ],
                tech_detail="mediaFoldersDialog check failed",
                out_fn=out_fn,
            )
            return 2

        ui.advance_to_review(main_win)
        snap = ui.read_review_snapshot(main_win)
    except UnexpectedModalError as exc:
        handoff_to_human(
            "iOpenPod 弹出了一个不在预期白名单内的提示窗口。",
            "为防止误点危险按钮（例如 Install Missing Tools），脚本已立刻停止。",
            ["先看一眼弹窗内容并手动处理或关掉（不要点 Install Missing Tools），回到主界面后重跑脚本。"],
            tech_detail=str(exc),
            out_fn=out_fn,
        )
        return 1
    except (UiContractError, OSError, RuntimeError) as exc:
        handoff_to_human(
            "脚本在 iOpenPod 界面里没找到预期控件或状态超时。",
            "可能是软件界面更新、权限不一致（UIPI），或扫描尚未完成。",
            ["留在当前界面人工完成操作，或关闭异常弹窗后运行 --probe 检查控件兼容性。"],
            tech_detail=str(exc),
            out_fn=out_fn,
        )
        return 1

    risk_codes = evaluate_review_risks(snap, config.max_net_bytes)
    _print_review_summary(snap, risk_codes, out_fn)

    if config.dry_run:
        out_fn("\n[--dry-run] 已安全停在 3  Review，未点击写入。")
        return 0

    if snap.filters_active:
        handoff_to_human(
            "3  Review 页面的筛选框或搜索框当前非空。",
            "有筛选条件时部分已勾选项目可能被隐藏，存在误同步风险。",
            ["在 iOpenPod 的 3  Review 页面清空搜索和筛选条件后再重新运行。"],
            tech_detail="filters_active=True",
            out_fn=out_fn,
        )
        return 1

    token = required_confirm_token(risk_codes)
    ans = input_fn(f"\n如确认无误并执行「{snap.execute_label}」，请完整输入 {token}（空回车或其他输入取消）：")
    if not check_confirmation(ans, token):
        out_fn("已取消，未点击写入（iOpenPod 停留在当前预览页，可自行点 Cancel 退出）。")
        return 3

    try:
        ui.assert_no_unexpected_modal(main_win)
        after = ui.read_review_snapshot(main_win)
        diffs = snapshots_match_for_toctou(snap, after)
        if diffs or after.filters_active:
            handoff_to_human(
                "你确认期间，iOpenPod 预览页的状态发生了变化。",
                "为防止写入与你刚才核对的内容不一致（TOCTOU），脚本已拦截本次点击。",
                [
                    "重新核对下面变化后的差异，再决定重新运行脚本：",
                    *(f"变更：{d}" for d in diffs),
                    *(["筛选/搜索框当前非空，请先清空。"] if after.filters_active else []),
                ],
                tech_detail="TOCTOU snapshot mismatch",
                out_fn=out_fn,
            )
            return 1
        ok, title, summary = ui.execute_and_wait(main_win)
    except UnexpectedModalError as exc:
        handoff_to_human(
            "执行前或执行期间出现未预期弹窗。",
            "脚本已停止自动操作，避免误点。",
            ["请勿直接拔盘，先看 iOpenPod 弹窗提示并手动处理。"],
            tech_detail=str(exc),
            out_fn=out_fn,
        )
        return 1
    except (UiContractError, OSError, RuntimeError) as exc:
        handoff_to_human(
            "等待同步结果超时或控件状态异常。",
            "同步可能仍在进行或已中断，脚本不会强杀进程或自动重试。",
            ["请勿直接拔盘；先查看 iOpenPod 界面进度，若失败需回滚请使用你事先保留的数据库备份快照。"],
            tech_detail=str(exc),
            out_fn=out_fn,
        )
        return 1

    if not ok:
        handoff_to_human(
            f"同步结束，但结果页报告警告或失败：{title}",
            summary or "未看到无警告标识。",
            ["请勿直接拔盘；先查看 iOpenPod 结果页和 Technical details，必要时使用既有数据库备份快照回滚。"],
            tech_detail=f"result_title={title!r}",
            out_fn=out_fn,
        )
        return 1

    out_fn(f"\n【同步完成】{title}\n{summary}")
    return 0


def build_config(argv: list[str] | None = None) -> SyncConfig:
    load_env()
    ap = argparse.ArgumentParser(description="通过 Windows UI Automation 半自动驱动 iOpenPod 完成单目录同步")
    ap.add_argument("--library", default="", help="覆盖 IPOD_LIBRARY_DIR")
    ap.add_argument("--exe", default="", help="覆盖 IPOD_OPENPOD_EXE")
    ap.add_argument("--drive", default="", help="可选：指定 iPod 盘符（如 F / F: / F:\\）")
    ap.add_argument("--exclude-file", default="", help="覆盖 IPOD_EXCLUDED_FILE")
    ap.add_argument("--max-net-gib", type=float, default=1.0, help="Net 异常告警阈值（GiB），默认 1.0")
    ap.add_argument("--dry-run", action="store_true", help="推进到 3  Review 输出摘要后退出，不点击写入")
    ap.add_argument("--probe", action="store_true", help="只读检查当前 iOpenPod 页面的 AutomationId 可用性")
    a = ap.parse_args(argv)

    library_dir = Path(a.library.strip()) if a.library.strip() else env_path("IPOD_LIBRARY_DIR", "./iPod")
    exe_raw = a.exe.strip() or os.environ.get("IPOD_OPENPOD_EXE", "").strip()
    exe_path = Path(exe_raw) if exe_raw else resolve_default_openpod_exe(REPO_ROOT)

    exp_raw = os.environ.get("IPOD_EXPECTED_M3U8", "").strip()
    expected_m3u8 = [p.strip() for p in exp_raw.split(";") if p.strip()] if exp_raw else []

    excl_raw = a.exclude_file.strip() or os.environ.get("IPOD_EXCLUDED_FILE", "").strip()
    exclude_file = Path(excl_raw) if excl_raw else None

    if not math.isfinite(a.max_net_gib) or a.max_net_gib <= 0:
        raise ValueError(f"--max-net-gib 必须为正数，当前为：{a.max_net_gib}")

    return SyncConfig(
        library_dir=library_dir,
        exe_path=exe_path,
        drive_hint=normalize_drive_hint(a.drive),
        expected_m3u8=expected_m3u8,
        exclude_file=exclude_file,
        max_net_bytes=round(a.max_net_gib * (1024**3)),
        dry_run=a.dry_run,
        probe=a.probe,
    )


def main(argv: list[str] | None = None) -> int:
    try:
        config = build_config(argv)
    except Exception as exc:
        handoff_to_human("启动参数解析失败。", str(exc), ["检查命令行参数与 .env 配置后重试。"])
        return 1
    try:
        ui = UiaClient()
    except Exception as exc:
        handoff_to_human(
            "初始化 Windows UI Automation 失败。",
            "无法加载 pythonnet 或系统 UIAutomationClient.dll。",
            ["确认使用 .\\.python\\python.exe（64 位 Windows + .NET Framework 4.x）运行。"],
            tech_detail=str(exc),
        )
        return 1
    return run_sync(config, ui)


if __name__ == "__main__":
    raise SystemExit(main())
