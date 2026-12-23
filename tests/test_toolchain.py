#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""iPod 音乐预处理工具链回归测试（P0 + P1）。

全部使用临时目录与 ffmpeg 动态生成的合成素材，不依赖真实曲库。
"""

import contextlib
import csv
import io
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "ipod-music-prep" / "scripts"
SCRIPTS = ROOT / "scripts"
for _p in (str(SCRIPTS), str(SKILL_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ipod_nano_prep as prep  # noqa: E402
import audit_library  # noqa: E402
import embed_lyrics  # noqa: E402
import gen_audit_report  # noqa: E402

from mutagen.id3 import (  # noqa: E402
    APIC, ID3, ID3NoHeaderError, TALB, TIT2, TPE1, USLT,
)
from openpyxl import load_workbook  # noqa: E402

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"


def quiet(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        return fn(*args, **kwargs)


def make_mp3(path: Path, seconds: float = 2.0, bitrate: str = "192k"):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-t", str(seconds), "-c:a", "libmp3lame", "-b:a", bitrate,
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def make_png(path: Path, size: int = 800):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"color=c=red:s={size}x{size}",
        "-frames:v", "1", str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return path.read_bytes()


def write_tags(path: Path, title="", artist="", album="", version=3,
               apic=None, uslt=None):
    try:
        tag = ID3(str(path))
    except ID3NoHeaderError:
        tag = ID3()
    for k in list(tag.keys()):
        del tag[k]
    if title:
        tag.add(TIT2(encoding=1, text=title))
    if artist:
        tag.add(TPE1(encoding=1, text=artist))
    if album:
        tag.add(TALB(encoding=1, text=album))
    if apic is not None:
        tag.add(APIC(encoding=0, mime="image/png", type=apic[0], desc="",
                     data=apic[1]))
    if uslt is not None:
        tag.add(USLT(encoding=1, lang="chi", desc="", text=uslt))
    tag.save(str(path), v1=0, v2_version=version)


class ToolchainTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    # 1
    def test_lrc_clean_netease_json_qrc_and_dialogue(self):
        text = "\n".join([
            "[ti:Test]",
            "[ar:Artist]",
            '{"t":0,"c":[{"tx":"作词: 张三"}]}',
            '{"t":0,"c":[{"tx":"作曲: 李四"}]}',
            '{"t":1,"c":[bad',
            "[00:01.00]编曲: 王五",
            "[00:02.00]第一句",
            "[00:02.00]第一句",
            "[00:03.00]<00:03.00>Man: <00:03.50>Hello",
            "[00:04.00][00:04.50]重复时间",
            "[1234,200]逐(0,100)字(100,200)行",
            "[00:05.00]Police: stop",
        ])
        plain = prep.lrc_to_plain(text)
        self.assertIn("第一句", plain)
        self.assertEqual(plain.count("第一句"), 1)
        self.assertIn("Man: Hello", plain)
        self.assertIn("Police: stop", plain)
        self.assertIn("逐字行", plain)
        self.assertNotIn("作词", plain)
        self.assertNotIn("作曲", plain)
        self.assertNotIn("编曲", plain)
        self.assertNotIn("{", plain)
        self.assertNotIn("[", plain)
        self.assertNotIn("<", plain)

        placeholder = prep.lrc_to_plain(
            '{"t":0,"c":[{"tx":"作词: 张三"}]}\n[00:01.00]作曲: 李四',
            placeholder="纯音乐，请欣赏",
        )
        self.assertEqual(placeholder, "纯音乐，请欣赏")
        self.assertEqual(prep.lrc_to_plain('{"t":0,"c":[{"tx":"作词: 张三"}]}'), "")

    # 2
    def test_ncm_origin_dir_backtrack_lrc_and_cover(self):
        origin = self.tmp / "origin"
        origin.mkdir()
        (origin / "alpha.mp3").write_bytes(b"\x00")
        (origin / "alpha.lrc").write_text("[00:01.00]hello", encoding="utf-8")
        (origin / "cover.jpg").write_bytes(b"\xff\xd8\xff\xd9")

        decoded = self.tmp / "out" / "_解码中"
        decoded.mkdir(parents=True)
        src = decoded / "alpha.mp3"
        src.write_bytes(b"\x00")

        self.assertEqual(prep.find_lrc(src, extra_dirs=[origin]),
                         origin / "alpha.lrc")
        self.assertEqual(prep.find_local_cover(src, "Some Album", extra_dirs=[origin]),
                         origin / "cover.jpg")

    # 3
    def test_full_pipeline_reuses_mp3_and_normalizes_tags_and_cover(self):
        src_dir = self.tmp / "input"
        src_dir.mkdir()
        song = src_dir / "周杰伦 - 晴天.mp3"
        make_mp3(song)
        (src_dir / "周杰伦 - 晴天.lrc").write_text(
            '[ti:晴天]\n[ar:周杰伦]\n'
            '{"t":0,"c":[{"tx":"作词: 周杰伦"}]}\n'
            "[00:00.00]故事的小黄花\n[00:01.00]从出生那年就飘着\n",
            encoding="utf-8",
        )
        make_png(src_dir / "cover.png", 800)

        out1 = self.tmp / "out_track_title"
        rc = quiet(prep.main, [str(src_dir), "-o", str(out1), "--no-online",
                               "--album", "测试专辑"])
        self.assertEqual(rc, 0)
        dest1 = out1 / "测试专辑" / "01 - 晴天.mp3"
        self.assertTrue(dest1.is_file())
        tag = ID3(str(dest1))
        self.assertEqual(tuple(tag.version[:2]), (2, 3))
        self.assertEqual(str(tag["TIT2"].text[0]), "晴天")
        self.assertEqual(str(tag["TPE1"].text[0]), "周杰伦")
        self.assertEqual(tag["TIT2"].encoding, 1)
        self.assertEqual(tag["TPE1"].encoding, 1)
        self.assertEqual(tag["TALB"].encoding, 1)
        ap = tag.getall("APIC")
        self.assertTrue(ap)
        self.assertEqual(int(ap[0].type), 3)
        w, h = prep.read_img_side(ap[0].data)
        self.assertLessEqual(max(w, h), 600)
        us = tag.getall("USLT")
        self.assertTrue(us)
        self.assertEqual(us[0].encoding, 1)
        lyr = str(us[0].text)
        self.assertIn("故事的小黄花", lyr)
        self.assertNotIn('{"t":', lyr)
        self.assertNotIn("作词", lyr)
        self.assertEqual(prep.audio_md5(song), prep.audio_md5(dest1))

        out2 = self.tmp / "out_artist_title"
        rc = quiet(prep.main, [str(src_dir), "-o", str(out2), "--no-online",
                               "--album", "测试专辑",
                               "--name-style", "artist-title"])
        self.assertEqual(rc, 0)
        dest2 = out2 / "测试专辑" / "周杰伦 - 晴天.mp3"
        self.assertTrue(dest2.is_file())
        self.assertEqual(str(ID3(str(dest2))["TPE1"].text[0]), "周杰伦")
        self.assertEqual(prep.audio_md5(song), prep.audio_md5(dest2))

    # 4
    def test_fix_cover_preserves_audio_md5(self):
        folder = self.tmp / "coverfix"
        folder.mkdir()
        p = folder / "song.mp3"
        make_mp3(p)
        png = make_png(self.tmp / "big.png", 800)
        write_tags(p, title="Song", artist="Artist", album="Album",
                   version=3, apic=(0, png))
        before = prep.audio_md5(p)
        rc = quiet(prep.main, ["--fix-cover", str(folder)])
        self.assertEqual(rc, 0)
        after = prep.audio_md5(p)
        self.assertEqual(before, after)
        tag = ID3(str(p))
        ap = tag.getall("APIC")
        self.assertTrue(ap)
        self.assertEqual(int(ap[0].type), 3)
        w, h = prep.read_img_side(ap[0].data)
        self.assertLessEqual(max(w, h), 600)

    # 5
    def test_verify_catches_dirty_uslt_bad_cover_and_preview_clip(self):
        p = self.tmp / "dirty.mp3"
        make_mp3(p)
        png = make_png(self.tmp / "big.png", 800)
        write_tags(
            p, title="Song", artist="Artist", album="Album", version=4,
            apic=(0, png),
            uslt='{"t":0,"c":[{"tx":"x"}]}\n[00:01.00]脏歌词',
        )
        t = prep.Track(src=p, cover=png, lyrics="dirty")
        issues = prep.verify(p, t)
        joined = "；".join(issues)
        for expected in ("ID3 版本 2.4", "封面帧不是 front cover",
                         "封面尺寸超600px", "歌词残留JSON", "歌词残留时间轴"):
            self.assertIn(expected, joined)

        longp = self.tmp / "long.mp3"
        make_mp3(longp, seconds=30.0)
        write_tags(longp, title="Long", artist="Artist", album="Album", version=3)
        t_clip = prep.Track(src=longp, official_duration=240.0)
        issues_clip = prep.verify(longp, t_clip)
        self.assertTrue(any("疑似试听片段" in x for x in issues_clip))
        t_unknown = prep.Track(src=longp, official_duration=0.0)
        issues_unknown = prep.verify(longp, t_unknown)
        self.assertFalse(any("疑似试听片段" in x for x in issues_unknown))

    # 6
    def test_work_failure_does_not_delete_existing_dest(self):
        src_p = self.tmp / "src.mp3"
        make_mp3(src_p)
        out_dir = self.tmp / "out6"
        out_dir.mkdir()
        dest = out_dir / "song.mp3"
        dest.write_bytes(b"KEEP")
        t = prep.Track(src=src_p, title="Song", artist="Artist", album="Album",
                       duration=2.0, sr=44100, ch=2, codec="mp3", br=192000,
                       dest=dest)
        args = types.SimpleNamespace(out=out_dir, force_transcode=False,
                                     bitrate="256k")
        orig = prep.write_tags

        def boom(path, track):
            raise RuntimeError("simulated failure")

        prep.write_tags = boom
        try:
            res = prep.work(t, args, "")
        finally:
            prep.write_tags = orig
        self.assertEqual(res.status, "失败")
        self.assertTrue(dest.is_file())
        self.assertEqual(dest.read_bytes(), b"KEEP")
        self.assertFalse((out_dir / "song.part.mp3").exists())

    # 7
    def test_audit_library_checks_id3v23_apic_type_and_both_name_styles(self):
        root = self.tmp / "lib"
        album_dir = root / "Album"
        album_dir.mkdir(parents=True)
        png = make_png(self.tmp / "big.png", 800)

        bad = album_dir / "Artist - Bad Song.mp3"
        make_mp3(bad)
        write_tags(bad, title="Bad Song", artist="Artist", album="Album",
                   version=4, apic=(0, png))

        good = album_dir / "01 - Test Song.mp3"
        make_mp3(good)
        write_tags(good, title="Test Song", artist="Artist", album="Album",
                   version=3)

        report = self.tmp / "audit.csv"
        rc = quiet(audit_library.main,
                   ["--root", str(root), "--report", str(report)])
        self.assertEqual(rc, 0)
        with open(report, encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        issues = [r for r in rows if r and r[0] in ("严重", "警告", "建议", "提示")]

        self.assertTrue(any(
            r[0] == "严重" and "type=0" in r[3] and "非 front cover" in r[3]
            and r[2].endswith("Artist - Bad Song.mp3")
            for r in issues))
        self.assertTrue(any(
            r[0] == "警告" and "ID3 版本 2.4" in r[3]
            and r[2].endswith("Artist - Bad Song.mp3")
            for r in issues))
        self.assertFalse(any(
            "文件名艺人" in r[3] and r[2].endswith("01 - Test Song.mp3")
            for r in issues))

    # 8
    def test_gen_audit_report_creates_three_sheets(self):
        csvp = self.tmp / "audit.csv"
        with open(csvp, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["级别", "类别", "文件", "问题描述"])
            w.writerow(["严重", "封面", r"Album\a.mp3",
                        "封面帧类型 type=0 非 front cover（iPod 不显示）"])
            w.writerow([])
            w.writerow(["— 明细 —"])
            w.writerow(["文件", "格式", "码率", "采样率", "大小MB", "标题", "艺人",
                        "专辑", "音轨", "年份", "封面", "歌词"])
            w.writerow(["Album\\a.mp3", "MPEG1 L3", "320 kbps CBR",
                        "44100 Hz / 2ch", "1.0", "Title", "Artist", "Album",
                        "1", "2024", "image/jpeg 600x600 10KB", "2行/20字"])
        out = self.tmp / "report.xlsx"
        scope = str(self.tmp / "scope")
        rc = quiet(gen_audit_report.main,
                   ["--src", str(csvp), "--out", str(out), "--scope", scope])
        self.assertEqual(rc, 0)
        self.assertTrue(out.is_file())
        wb = load_workbook(out)
        self.assertEqual(wb.sheetnames, ["体检汇总", "逐首明细", "问题清单"])
        self.assertIn(scope, str(wb["体检汇总"]["A2"].value))

    # 9
    def test_embed_lyrics_cli_md5_and_tag_fallback(self):
        music = self.tmp / "music"
        music.mkdir()
        p = music / "01 - 晴天.mp3"
        make_mp3(p)
        write_tags(p, title="晴天", artist="周杰伦", album="叶惠美", version=3)
        lrc_dir = self.tmp / "lrc"
        lrc_dir.mkdir()
        (lrc_dir / "周杰伦 - 晴天.lrc").write_text(
            '{"t":0,"c":[{"tx":"作词: 周杰伦"}]}\n'
            "[00:00.00]故事的小黄花\n[00:01.00]从出生那年就飘着\n",
            encoding="utf-8",
        )
        before = embed_lyrics.audio_md5(p)
        rc = quiet(embed_lyrics.main,
                   ["--music", str(music), "--lrc-dir", str(lrc_dir)])
        self.assertEqual(rc, 0)
        tag = ID3(str(p))
        us = tag.getall("USLT")
        self.assertTrue(us)
        txt = str(us[0].text)
        self.assertEqual(us[0].encoding, 1)
        self.assertIn("故事的小黄花", txt)
        self.assertIn("从出生那年就飘着", txt)
        self.assertNotIn("作词", txt)
        self.assertNotIn('{"t":', txt)
        self.assertNotIn("[", txt)
        self.assertEqual(before, embed_lyrics.audio_md5(p))

    # 10
    def test_instrumental_without_lrc_gets_placeholder(self):
        src_dir = self.tmp / "inst_src"
        out_default = self.tmp / "inst_out_default"
        out_empty = self.tmp / "inst_out_empty"
        src = src_dir / "JABBERLOOP - Orange.mp3"
        make_mp3(src, seconds=4)
        write_tags(src, title="Orange", artist="JABBERLOOP",
                   album="Orange / continuum",
                   apic=(3, make_png(self.tmp / "inst_cover.png", size=300)))

        rc = quiet(prep.main, [
            str(src), "-o", str(out_default), "--flat",
            "--name-style", "artist-title", "--no-online",
            "--report", str(self.tmp / "inst_default.csv"),
        ])
        self.assertEqual(rc, 0)
        us = ID3(str(out_default / "JABBERLOOP - Orange.mp3")).getall("USLT")
        self.assertTrue(us)
        self.assertEqual(us[0].encoding, 1)
        self.assertEqual(us[0].lang, "chi")
        self.assertEqual(us[0].desc, "")
        self.assertEqual(str(us[0].text), "纯音乐，请欣赏")

        rc2 = quiet(prep.main, [
            str(src), "-o", str(out_empty), "--flat",
            "--name-style", "artist-title", "--no-online",
            "--lyrics-placeholder", "",
            "--report", str(self.tmp / "inst_empty.csv"),
        ])
        self.assertEqual(rc2, 0)
        self.assertFalse(
            ID3(str(out_empty / "JABBERLOOP - Orange.mp3")).getall("USLT")
        )

        # 仅有元信息的外部 .lrc 不应遮蔽真实内嵌歌词；--no-lyrics 应同时屏蔽内嵌与占位
        emb_dir = self.tmp / "emb_src"
        out_emb = self.tmp / "emb_out"
        out_nolyr = self.tmp / "nolyr_out"
        emb = emb_dir / "Artist - Song.mp3"
        make_mp3(emb, seconds=4)
        write_tags(emb, title="Song", artist="Artist", album="Alb",
                   apic=(3, make_png(self.tmp / "emb_cover.png", size=300)),
                   uslt="真实内嵌歌词第一行")
        (emb_dir / "Artist - Song.lrc").write_text(
            "[00:00.00]作词: 张三\n[00:01.00]作曲: 李四\n", encoding="utf-8"
        )
        rc3 = quiet(prep.main, [
            str(emb), "-o", str(out_emb), "--flat",
            "--name-style", "artist-title", "--no-online",
            "--report", str(self.tmp / "emb.csv"),
        ])
        self.assertEqual(rc3, 0)
        us3 = ID3(str(out_emb / "Artist - Song.mp3")).getall("USLT")
        self.assertTrue(us3)
        self.assertEqual(str(us3[0].text), "真实内嵌歌词第一行")

        rc4 = quiet(prep.main, [
            str(emb), "-o", str(out_nolyr), "--flat",
            "--name-style", "artist-title", "--no-online", "--no-lyrics",
            "--report", str(self.tmp / "nolyr.csv"),
        ])
        self.assertEqual(rc4, 0)
        self.assertFalse(ID3(str(out_nolyr / "Artist - Song.mp3")).getall("USLT"))


if __name__ == "__main__":
    unittest.main()
