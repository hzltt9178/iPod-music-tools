#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""iopenpod_sync.py / _exclusions.py / netease_order.py --exclude-file 单元测试。

全部使用临时目录与 fake UIA 对象，不依赖真机 iPod 或 .NET 运行时。
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
TESTS = ROOT / "tests"
for _p in (str(SCRIPTS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _exclusions as excl  # noqa: E402
import iopenpod_sync as sync  # noqa: E402
import netease_order as norder  # noqa: E402
from test_toolchain import make_mp3, write_tags  # noqa: E402


def _make_snapshot(**overrides) -> sync.SyncReviewSnapshot:
    base = dict(
        device_name="Patrick's iPod",
        device_model="iPod Nano 5th Gen",
        track_summary="534 tracks",
        used_text="Used: 5.7 GiB / 14.9 GiB",
        net_text="Net: +12.0 MiB",
        net_bytes=12 * 1024**2,
        remaining_text="About 9.2 GiB free after Sync",
        page_meta="1 of 1 media changes selected",
        groups=[sync.ReviewGroupSummary("Add Items", 1, 1)],
        playlists_checked=True,
        playlists_detail="Choose which Playlists to update.",
        playlist_rows=[sync.PlaylistSyncRow("主歌单", "主歌单", "Reorder")],
        review_summary="1 of 1 selected",
        execute_label="Sync Selected",
        filters_active=False,
    )
    base.update(overrides)
    return sync.SyncReviewSnapshot(**base)


def _ok_preflight(config: sync.SyncConfig) -> sync.PreflightResult:
    return sync.PreflightResult(
        tools={"ffmpeg": "ffmpeg", "ffprobe": "ffprobe", "fpcalc": "fpcalc"},
        removable_drives=["F:\\"],
        library_dir=config.library_dir,
        active_m3u8=[config.library_dir / "main.m3u8"],
        extra_m3u8=[],
        errors=[],
        warnings=[],
    )


class FakeUi:
    def __init__(self, snapshots=None, source_ok=True, source_msg="D:\\iPod", exec_result=(True, "Sync completed successfully", "1 saved"), modal_err=None, contract_err=None):
        self.snapshots = list(snapshots or [_make_snapshot()])
        self.source_ok = source_ok
        self.source_msg = source_msg
        self.exec_result = exec_result
        self.modal_err = modal_err
        self.contract_err = contract_err
        self.executed = 0

    def attach_or_launch(self, exe_path):
        if self.contract_err:
            raise self.contract_err
        return object()

    def open_media_folders_dialog(self, main_win):
        if self.modal_err:
            raise self.modal_err
        return object()

    def verify_single_source_folder(self, dialog, expected_dir):
        return self.source_ok, self.source_msg

    def advance_to_review(self, main_win):
        if self.modal_err:
            raise self.modal_err

    def assert_no_unexpected_modal(self, main_win):
        if self.modal_err:
            raise self.modal_err

    def read_review_snapshot(self, main_win):
        if len(self.snapshots) > 1:
            return self.snapshots.pop(0)
        return self.snapshots[0]

    def execute_and_wait(self, main_win):
        self.executed += 1
        return self.exec_result


class IopenpodSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="iopenpod_test_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_net_bytes_units(self):
        self.assertEqual(sync.parse_net_bytes("Net: +0 B"), 0)
        self.assertEqual(sync.parse_net_bytes("Net: +12.5 MiB"), round(12.5 * 1024**2))
        self.assertEqual(sync.parse_net_bytes("+1.4 GiB"), round(1.4 * 1024**3))
        self.assertEqual(sync.parse_net_bytes("Net: -500 kB"), -500_000)
        self.assertEqual(sync.parse_net_bytes("Net: \u2212500 KB"), -500_000)
        self.assertIsNone(sync.parse_net_bytes("calculating..."))
        self.assertIsNone(sync.parse_net_bytes("12 TB"))

    def test_parse_group_selected(self):
        self.assertEqual(sync.parse_group_selected("0 of 534 selected"), (0, 534))
        self.assertEqual(sync.parse_group_selected("314 of 314 selected"), (314, 314))
        with self.assertRaises(sync.UiContractError):
            sync.parse_group_selected("invalid")

    def test_exclusions_normalization_and_missing_file(self):
        ex_file = self.tmp / "exclude.txt"
        ex_file.write_text("# comment\n口琴版Luv (sic.) pt3 — 示例艺人\n", encoding="utf-8-sig")
        rules = excl.load_exclusions(ex_file)
        # 标点/下划线/空格差异及顺序反转均命中
        self.assertIsNotNone(excl.matches_exclusion(rules, "口琴版luv (sic_) pt3", "示例艺人"))
        self.assertIsNotNone(excl.matches_exclusion(rules, "示例艺人", "口琴版Luvsicpt3"))
        self.assertIsNone(excl.matches_exclusion(rules, "口琴版Luv (sic.) pt3", "别的艺人"))
        with self.assertRaises(FileNotFoundError):
            excl.load_exclusions(self.tmp / "nope.txt")

    def test_validate_m3u8_bom_extinf_skip_and_split(self):
        lib = self.tmp / "lib"
        lib.mkdir()
        song = lib / "good.mp3"
        song.write_bytes(b"mp3")
        outside = self.tmp / "outside.mp3"
        outside.write_bytes(b"mp3")

        active = lib / "main.m3u8"
        active.write_text(
            f"#EXTM3U\n#EXTINF:100,测试曲 — 示例艺人\n{song}\n{outside}\n",
            encoding="utf-8-sig",
        )
        # 子目录多余脏歌单仅告警不阻断
        sub = lib / "old"
        sub.mkdir()
        (sub / "backup.m3u8").write_text("#EXTM3U\nmissing.mp3\n", encoding="utf-8")
        # _需处理 目录应跳过
        skip_dir = lib / "_需处理"
        skip_dir.mkdir()
        (skip_dir / "ignored.m3u8").write_text("bad.mp3\n", encoding="utf-8")

        ex_file = self.tmp / "ex.txt"
        ex_file.write_text("测试曲 — 示例艺人\n", encoding="utf-8")
        rules = excl.load_exclusions(ex_file)

        act, ext, errs, warns = sync.validate_m3u8_files(lib, ["main.m3u8"], rules)
        self.assertEqual([p.name for p in act], ["main.m3u8"])
        self.assertEqual([p.name for p in ext], ["backup.m3u8"])
        self.assertTrue(any("排除规则" in e for e in errs))
        self.assertTrue(any("backup.m3u8" in w for w in warns))
        self.assertTrue(any("超出曲库目录" in w for w in warns))
        self.assertFalse(any("ignored.m3u8" in w for w in warns))

        # IPOD_EXPECTED_M3U8 传完整路径也必须命中活跃歌单并触发硬阻断
        act_full, _, errs_full, _ = sync.validate_m3u8_files(lib, [str(active)], rules)
        self.assertEqual([p.name for p in act_full], ["main.m3u8"])
        self.assertTrue(any("排除规则" in e for e in errs_full))

        # 0 个 .m3u8 只告警不报错
        empty_lib = self.tmp / "empty"
        empty_lib.mkdir()
        _, _, errs2, warns2 = sync.validate_m3u8_files(empty_lib, [], [])
        self.assertEqual(errs2, [])
        self.assertTrue(warns2)

    def test_evaluate_risks_and_confirmation_tokens(self):
        # Net: +0 B 但 Add + Remove 抵消
        snap_swap = _make_snapshot(
            net_text="Net: +0 B",
            net_bytes=0,
            page_meta="20 of 20 media changes selected",
            groups=[
                sync.ReviewGroupSummary("Add Items", 10, 10),
                sync.ReviewGroupSummary("Remove Items", 10, 10),
            ],
            playlist_rows=[sync.PlaylistSyncRow("新名", "Create new Playlist", "Create · 10 added, 0 removed")],
            playlists_checked=False,
        )
        codes = sync.evaluate_review_risks(snap_swap, 1024**3)
        self.assertIn("RISK_DELETE", codes)
        self.assertIn("RISK_NET", codes)
        self.assertIn("RISK_NEW_PLAYLIST", codes)
        self.assertIn("RISK_PLAYLIST_OFF", codes)
        self.assertEqual(sync.required_confirm_token(codes), "CONFIRM-DELETE-AND-NET")
        self.assertEqual(sync.required_confirm_token(["RISK_DELETE"]), "CONFIRM-DELETE")
        self.assertEqual(sync.required_confirm_token(["RISK_NET"]), "CONFIRM-NET")
        self.assertEqual(sync.required_confirm_token(["RISK_NEW_PLAYLIST"]), "SYNC")
        self.assertFalse(sync.check_confirmation("", "SYNC"))
        self.assertFalse(sync.check_confirmation("y", "SYNC"))
        self.assertTrue(sync.check_confirmation("  confirm-delete-and-net ", "CONFIRM-DELETE-AND-NET"))

        # 单数 media change 正常通过，无法解析的非空 page_meta 必须触发 RISK_NET
        self.assertEqual(
            sync.evaluate_review_risks(_make_snapshot(page_meta="1 of 1 media change selected"), 1024**3),
            [],
        )
        self.assertIn(
            "RISK_NET",
            sync.evaluate_review_risks(_make_snapshot(page_meta="unexpected summary"), 1024**3),
        )

    def test_playlist_rows_filter_and_config_guards(self):
        # 正常 3 列与错位列（非 3 的倍数）
        rows = sync.parse_playlist_rows(["歌单A", "旧歌单", "Rename · Reorder"])
        self.assertEqual(rows, [sync.PlaylistSyncRow("歌单A", "旧歌单", "Rename · Reorder")])
        with self.assertRaises(sync.UiContractError):
            sync.parse_playlist_rows(["歌单A", "旧歌单"])

        # 筛选/搜索框非空判定（占位文本 vs 实际输入）
        self.assertFalse(sync.is_filter_value_active("plan_search", ""))
        self.assertFalse(sync.is_filter_value_active("plan_search", "Search the Sync Plan"))
        self.assertTrue(sync.is_filter_value_active("plan_search", "周杰伦"))
        self.assertFalse(sync.is_filter_value_active("action_filter", "All Actions"))
        self.assertTrue(sync.is_filter_value_active("action_filter", "Remove"))

        # read_value 必须优先读 ValuePattern.Value，不被 Current.Name 占位掩盖
        class _FakeEl:
            class Current:
                Name = "Search the Sync Plan"
            def GetCurrentPattern(self, _pat):
                class _VP:
                    class Current:
                        Value = "typed-query"
                return _VP()
        fake_ui = sync.UiaClient.__new__(sync.UiaClient)
        fake_ui._ValuePattern = type("_P", (), {"Pattern": object()})
        self.assertEqual(fake_ui.read_value(_FakeEl()), "typed-query")

        # --max-net-gib 非法阈值
        for bad in ("0", "-1", "nan", "inf"):
            with self.assertRaises(ValueError):
                sync.build_config(["--max-net-gib", bad])

    def test_handoff_to_human_format(self):
        lines: list[str] = []
        sync.handoff_to_human("弹窗挡住了", "怕点错", ["关掉弹窗"], "title=Foo", out_fn=lines.append)
        joined = "\n".join(lines)
        self.assertIn("【现在的情况】", joined)
        self.assertIn("【为什么停下】", joined)
        self.assertIn("【你接下来怎么做】", joined)
        self.assertTrue(lines[-1].startswith("[排查信息]"))

    def test_run_sync_flows(self):
        cfg = sync.SyncConfig(library_dir=self.tmp, exe_path=self.tmp / "iOpenPod.exe", dry_run=True)
        out: list[str] = []

        # --dry-run 不调用 execute_and_wait，并展示 Refresh Library 文案
        ui_dry = FakeUi([_make_snapshot(execute_label="Refresh Library", net_text="Net: +0 B", net_bytes=0, page_meta="0 of 0 media changes selected", groups=[])])
        rc = sync.run_sync(cfg, ui_dry, input_fn=lambda _: "SYNC", out_fn=out.append, preflight_fn=_ok_preflight)
        self.assertEqual(rc, 0)
        self.assertEqual(ui_dry.executed, 0)
        self.assertTrue(any("Refresh Library" in s for s in out))

        # TOCTOU 漂移拦截
        cfg_run = sync.SyncConfig(library_dir=self.tmp, exe_path=self.tmp / "iOpenPod.exe", dry_run=False)
        ui_toctou = FakeUi([
            _make_snapshot(net_text="Net: +12.0 MiB", net_bytes=12 * 1024**2),
            _make_snapshot(net_text="Net: +500.0 MiB", net_bytes=500 * 1024**2),
        ])
        out2: list[str] = []
        rc = sync.run_sync(cfg_run, ui_toctou, input_fn=lambda _: "SYNC", out_fn=out2.append, preflight_fn=_ok_preflight)
        self.assertEqual(rc, 1)
        self.assertEqual(ui_toctou.executed, 0)
        self.assertTrue(any("TOCTOU" in s for s in out2))

        # 用户取消返回 3
        ui_cancel = FakeUi([_make_snapshot()])
        self.assertEqual(sync.run_sync(cfg_run, ui_cancel, input_fn=lambda _: "", out_fn=lambda _: None, preflight_fn=_ok_preflight), 3)
        self.assertEqual(ui_cancel.executed, 0)

        # 源目录或 Recurse 开关不符返回 2
        ui_src = FakeUi(source_ok=False, source_msg="Recurse 未开启")
        self.assertEqual(sync.run_sync(cfg_run, ui_src, input_fn=lambda _: "SYNC", out_fn=lambda _: None, preflight_fn=_ok_preflight), 2)

        # 未知弹窗与 UiContractError 返回 1 且输出三段中文
        out3: list[str] = []
        ui_modal = FakeUi(modal_err=sync.UnexpectedModalError("Install Missing Tools"))
        self.assertEqual(sync.run_sync(cfg_run, ui_modal, input_fn=lambda _: "SYNC", out_fn=out3.append, preflight_fn=_ok_preflight), 1)
        self.assertIn("【现在的情况】", "\n".join(out3))

        ui_contract = FakeUi(contract_err=sync.UiContractError("missing id"))
        self.assertEqual(sync.run_sync(cfg_run, ui_contract, input_fn=lambda _: "SYNC", out_fn=lambda _: None, preflight_fn=_ok_preflight), 1)

        # 结果页非成功返回 1
        ui_fail = FakeUi(exec_result=(False, "Sync failed", "IO error"))
        self.assertEqual(sync.run_sync(cfg_run, ui_fail, input_fn=lambda _: "SYNC", out_fn=lambda _: None, preflight_fn=_ok_preflight), 1)
        self.assertEqual(ui_fail.executed, 1)

        # 执行阶段抛出 RuntimeError 必须走三段安全交接（提示请勿拔盘）而非崩溃
        class _RuntimeErrUi(FakeUi):
            def execute_and_wait(self, main_win):
                raise RuntimeError("COM transient error")

        out4: list[str] = []
        self.assertEqual(
            sync.run_sync(cfg_run, _RuntimeErrUi(), input_fn=lambda _: "SYNC", out_fn=out4.append, preflight_fn=_ok_preflight),
            1,
        )
        self.assertIn("请勿直接拔盘", "\n".join(out4))

    def test_netease_order_exclude_file_end_to_end(self):
        music = self.tmp / "music"
        music.mkdir()
        out_dir = self.tmp / "out"
        p1 = music / "Artist A - Song One.mp3"
        p2 = music / "Artist B - Bad (sic.) Track.mp3"
        make_mp3(p1)
        make_mp3(p2)
        write_tags(p1, title="Song One", artist="Artist A", album="Test")
        write_tags(p2, title="Bad (sic.) Track", artist="Artist B", album="Test")

        order = self.tmp / "order.csv"
        order.write_text("title,artist\nSong One,Artist A\nBad (sic.) Track,Artist B\n", encoding="utf-8")
        ex_file = self.tmp / "exclude.txt"
        ex_file.write_text("Bad (sic.) Track — Artist B\n", encoding="utf-8")

        with mock.patch.dict(os.environ, {"IPOD_EXCLUDED_FILE": ""}, clear=False):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = norder.main([
                    "--order", str(order),
                    "--music", str(music),
                    "--out", str(out_dir),
                    "--name", "list.m3u8",
                    "--exclude-file", str(ex_file),
                    "--absolute",
                ])
        self.assertEqual(rc, 0)
        m3u_text = (out_dir / "list.m3u8").read_text(encoding="utf-8")
        self.assertIn("Song One", m3u_text)
        self.assertNotIn("Bad (sic.) Track", m3u_text)
        self.assertIn("已按排除清单过滤：1 首", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
