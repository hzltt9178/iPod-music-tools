#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
audit_library.py — 对 iPod 待导入目录做全量体检。

检查维度：
  A 格式  ：是否为真 MPEG Layer III（排除 flac/m4a 改后缀）、采样率、声道、CBR/VBR
  B 码率  ：逐首实测（按帧扫描，非估算），统计分布与异常
  C 信息  ：TIT2/TPE1/TALB/TRCK/TDRC 齐全性、空值、乱码、与文件名一致性
  D 封面  ：APIC 存在性、MIME、图像尺寸、字节大小、数据可用性
  E 歌词  ：USLT 存在性、行数、编码、异常（空/残留时间轴/元信息/占位）

输出：控制台摘要 + CSV 明细（UTF-8 BOM，Excel 可直接打开）
"""

import argparse
import csv
import os
import re
import struct
import sys
from pathlib import Path

from mutagen.id3 import ID3
from mutagen.mp3 import MP3

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from _env import env_path  # noqa: E402

ROOT = env_path("IPOD_STAGING_DIR", "./staging")
REPORT = env_path("IPOD_AUDIT_CSV", "./audit_report.csv")

BR_V1_L3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]
BR_V2_L3 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]
SR = {3: [44100, 48000, 32000, 0], 2: [22050, 24000, 16000, 0], 0: [11025, 12000, 8000, 0]}

MOJI = re.compile(r"[\ufffd\u25a1]")          # 替换字符 / 方块
TS = re.compile(r"\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]")
META_LINE = re.compile(r"^(作词|作曲|编曲|录音|混音|母带|制作人|出品人|发行)\s*[:：]")
URL = re.compile(r"https?://|www\.", re.I)


def id3_offset(d):
    if d[:3] != b"ID3":
        return 0
    sz = (d[6] << 21) | (d[7] << 14) | (d[8] << 7) | d[9]
    return 10 + sz + (10 if d[5] & 0x10 else 0)


def scan_frames(path, max_frames=200):
    """返回 (版本, 层, 采样率, [码率...], 声道数)；解析失败返回 None。

    注意：本库多数文件内嵌封面，ID3v2 标签可达数 MB，因此必须
    先由文件头算出标签长度、seek 跳过，再读取音频区，不能只读固定前缀。
    """
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            off = 0
            if head[:3] == b"ID3":
                sz = (head[6] << 21) | (head[7] << 14) | (head[8] << 7) | head[9]
                off = 10 + sz + (10 if head[5] & 0x10 else 0)
            f.seek(off)
            d = f.read(1024 * 256)
            base = off
    except Exception:
        return None
    if not d:
        return None
    i, ver, layer = 0, None, None
    start = None
    while i < len(d) - 4:
        if d[i] == 0xFF and (d[i + 1] & 0xE0) == 0xE0:
            v = (d[i + 1] >> 3) & 0x03
            l = (d[i + 1] >> 1) & 0x03
            br_i = (d[i + 2] >> 4) & 0x0F
            sr_i = (d[i + 2] >> 2) & 0x03
            if v != 1 and l == 1 and 1 <= br_i <= 14 and sr_i != 3:
                ver, layer, start = v, l, i
                break
        i += 1
    if start is None:
        # 音频区前部没帧头，可能是 ID3 之外的前置垃圾，回退整文件前 1MB 再试
        try:
            with open(path, "rb") as f:
                d = f.read(1024 * 1024)
            base = 0
            for j in range(max(0, len(d) - 4)):
                if d[j] == 0xFF and (d[j + 1] & 0xE0) == 0xE0:
                    v = (d[j + 1] >> 3) & 0x03
                    l = (d[j + 1] >> 1) & 0x03
                    br_i = (d[j + 2] >> 4) & 0x0F
                    sr_i = (d[j + 2] >> 2) & 0x03
                    if v != 1 and l == 1 and 1 <= br_i <= 14 and sr_i != 3:
                        ver, layer, start = v, l, j
                        break
        except Exception:
            return None
        if start is None:
            return None

    rates, sr, chans, pos = [], None, None, start
    while pos < len(d) - 4 and len(rates) < max_frames:
        if d[pos] != 0xFF or (d[pos + 1] & 0xE0) != 0xE0:
            break
        v = (d[pos + 1] >> 3) & 0x03
        br_i = (d[pos + 2] >> 4) & 0x0F
        sr_i = (d[pos + 2] >> 2) & 0x03
        pad = (d[pos + 2] >> 1) & 0x01
        mode = (d[pos + 3] >> 6) & 0x03
        if v == 1 or br_i == 0 or br_i == 15 or sr_i == 3:
            break
        br = (BR_V1_L3 if v == 3 else BR_V2_L3)[br_i]
        s = SR[v][sr_i]
        if sr is None:
            sr, chans = s, (1 if mode == 3 else 2)
        rates.append(br)
        flen = int((144000 if v == 3 else 72000) * br / s) + pad
        if flen <= 4:
            break
        pos += flen
        if pos >= len(d) - 4:
            break
    if not rates:
        return None
    return ver, layer, sr, rates, chans


def img_size(b):
    """无依赖解析 PNG / JPEG 尺寸。"""
    try:
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", b[16:24])
            return w, h
        if b[:2] == b"\xff\xd8":
            i = 2
            while i < len(b) - 9:
                if b[i] != 0xFF:
                    i += 1
                    continue
                m = b[i + 1]
                if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7:
                    i += 2
                    continue
                seg = struct.unpack(">H", b[i + 2:i + 4])[0]
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                         0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", b[i + 5:i + 9])
                    return w, h
                i += 2 + seg
    except Exception:
        pass
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="对 iPod 待导入目录做全量体检")
    ap.add_argument("--root", default=str(ROOT), help="体检根目录（默认 %s）" % ROOT)
    ap.add_argument("--report", default=str(REPORT), help="CSV 报告路径（默认 %s）" % REPORT)
    args = ap.parse_args(argv)
    root = Path(args.root)
    report = Path(args.report)

    files = sorted(p for p in root.rglob("*") if p.suffix.lower() == ".mp3")
    rows, issues = [], []

    def add(sev, kind, name, detail):
        issues.append([sev, kind, name, detail])

    for p in files:
        name = p.name
        rel = str(p.relative_to(root))
        rec = {"文件": rel, "大小MB": round(p.stat().st_size / 1024 / 1024, 2)}

        # ---------- A/B 格式与码率 ----------
        fr = scan_frames(p)
        fmt, br_txt, sr_txt = "未知", "", ""
        if fr is None:
            add("严重", "格式", rel, "无法解析出有效 MPEG 帧（疑似非 mp3 或文件损坏）")
            fmt = "无有效帧"
        else:
            ver, layer, sr, rates, chans = fr
            uniq = sorted(set(rates))
            mode = "CBR" if len(uniq) == 1 else "VBR"
            fmt = "MPEG%s L3" % ("1" if ver == 3 else ("2" if ver == 2 else "2.5"))
            sr_txt = "%d Hz / %dch" % (sr, chans)
            br_txt = "%d kbps %s" % (uniq[0] if mode == "CBR" else round(sum(rates) / len(rates)), mode)
            if mode == "VBR":
                br_txt += "(%d-%d)" % (uniq[0], uniq[-1])
            if sr != 44100:
                add("提示", "采样率", rel, "采样率 %d Hz，非 44.1 kHz" % sr)
            if mode == "CBR" and uniq[0] < 192:
                add("警告", "码率", rel, "CBR 仅 %d kbps" % uniq[0])
            elif mode == "VBR" and sum(rates) / len(rates) < 160:
                add("警告", "码率", rel, "平均码率仅 %d kbps" % round(sum(rates) / len(rates)))
            if ver != 3:
                add("提示", "格式", rel, "MPEG%s，非 MPEG1，老机型兼容性略低" % ("2" if ver == 2 else "2.5"))

        rec["格式"] = fmt
        rec["码率"] = br_txt
        rec["采样率"] = sr_txt

        # ---------- C 标签信息 ----------
        try:
            tag = ID3(p)
        except Exception as e:
            add("严重", "标签", rel, "ID3 读取失败: %s" % e)
            rows.append(rec)
            continue

        v = tag.version
        if tuple(v[:2]) != (2, 3):
            add("警告", "标签", rel, "ID3 版本 %d.%d（iPod 要求 2.3）" % (v[0], v[1]))

        def t(k):
            v = tag.get(k)
            return str(v).strip() if v else ""

        title, artist, album = t("TIT2"), t("TPE1"), t("TALB")
        trackno = str(tag.get("TRCK", "") or "").strip()
        year = str(tag.get("TDRC", "") or tag.get("TYER", "") or "").strip()
        rec.update({"标题": title, "艺人": artist, "专辑": album, "音轨": trackno, "年份": year})

        if not title:
            add("严重", "信息", rel, "缺标题 TIT2")
        if not artist:
            add("严重", "信息", rel, "缺艺人 TPE1")
        if not album:
            add("建议", "信息", rel, "缺专辑 TALB")
        if not trackno:
            add("建议", "信息", rel, "缺音轨号 TRCK")
        if not year:
            add("建议", "信息", rel, "缺年份 TDRC")
        for k, v in (("标题", title), ("艺人", artist), ("专辑", album)):
            if v and MOJI.search(v):
                add("严重", "乱码", rel, "%s 含替换字符/方块：%r" % (k, v[:40]))

        # 文件名与标签一致性（兼容 "艺人 - 标题" 与 "01 - 标题" 两种命名）
        stem = p.stem
        if title:
            m_no = re.match(r"^\d{1,3}\s*-\s*(.+)$", stem)
            if m_no:
                f_title = m_no.group(1).strip()
                if f_title != title:
                    add("建议", "命名", rel, "文件名标题「%s」≠ 标签 TIT2「%s」" % (f_title, title))
            elif " - " in stem:
                f_art, f_title = stem.split(" - ", 1)
                if f_title.strip() != title:
                    add("建议", "命名", rel, "文件名标题「%s」≠ 标签 TIT2「%s」" % (f_title, title))
                if artist and f_art.strip() != artist and artist.split("/")[0] not in f_art:
                    add("建议", "命名", rel, "文件名艺人「%s」≠ 标签 TPE1「%s」" % (f_art, artist))
            elif stem != title:
                add("提示", "命名", rel, "文件名不含「 - 」，与标题不一致")

        # 专辑目录 vs TALB
        parent = p.parent.name
        if album and parent != album and parent not in ("待导入",):
            add("提示", "命名", rel, "所在目录「%s」≠ 专辑标签「%s」" % (parent, album))

        # ---------- D 封面 ----------
        apics = tag.getall("APIC")
        if not apics:
            add("警告", "封面", rel, "无内嵌封面 APIC")
            rec["封面"] = "无"
        else:
            a = apics[0]
            data = a.data or b""
            sz = img_size(data)
            rec["封面"] = "%s %s %dKB" % (a.mime or "?", ("%dx%d" % sz) if sz else "尺寸未知",
                                          len(data) // 1024)
            if int(a.type) != 3:
                add("严重", "封面", rel,
                    "封面帧类型 type=%d 非 front cover（iPod 不显示）" % int(a.type))
            if not data:
                add("严重", "封面", rel, "APIC 帧存在但数据为空")
            elif sz is None:
                add("警告", "封面", rel, "封面图像无法解析（%s，%d 字节）" % (a.mime, len(data)))
                if len(data) > 400 * 1024:
                    add("建议", "封面", rel,
                        "封面超过 600px 或 400KB（可用 --fix-cover 归一化）")
            else:
                w, h = sz
                if w < 200 or h < 200:
                    add("警告", "封面", rel, "封面分辨率偏低 %dx%d" % (w, h))
                if w != h:
                    add("提示", "封面", rel, "封面非正方形 %dx%d" % (w, h))
                if max(w, h) > 600 or len(data) > 400 * 1024:
                    add("建议", "封面", rel,
                        "封面超过 600px 或 400KB（可用 --fix-cover 归一化）")
            if len(data) > 3 * 1024 * 1024:
                add("提示", "封面", rel, "封面 %.1f MB 偏大" % (len(data) / 1024 / 1024))
            if len(apics) > 1:
                add("提示", "封面", rel, "存在 %d 个 APIC 帧" % len(apics))

        # ---------- E 歌词 ----------
        us = tag.getall("USLT")
        if not us:
            rec["歌词"] = "无"
            add("警告", "歌词", rel, "无 USLT 歌词")
        else:
            txt = str(us[0].text)
            lines = [x for x in txt.splitlines() if x.strip()]
            rec["歌词"] = "%d行/%d字" % (len(lines), len(txt))
            if not txt.strip():
                add("严重", "歌词", rel, "USLT 存在但内容为空")
            if TS.search(txt):
                add("严重", "歌词", rel, "歌词残留时间轴标记")
            if '{"t":' in txt:
                add("严重", "歌词", rel, "歌词残留 JSON 结构")
            bad_meta = [x for x in lines if META_LINE.match(x)]
            if bad_meta:
                add("警告", "歌词", rel, "含制作人员行：%s" % bad_meta[0][:30])
            if URL.search(txt):
                add("提示", "歌词", rel, "歌词含网址")
            if len(lines) == 1 and lines[0] != "纯音乐，请欣赏":
                add("提示", "歌词", rel, "歌词仅 1 行：%s" % lines[0][:20])
            if us[0].lang != "chi":
                add("提示", "歌词", rel, "USLT 语言码为 %s" % us[0].lang)
            if us[0].encoding != 1:
                add("提示", "歌词", rel, "USLT 编码非 UTF-16（encoding=%d）" % us[0].encoding)

        rows.append(rec)

    # ---------- 输出 ----------
    print("=" * 62)
    print("体检范围：%s" % root)
    print("样本数量：%d 首" % len(files))
    print("=" * 62)

    from collections import Counter
    fmt_c = Counter(r["格式"] for r in rows)
    print("\n[格式]")
    for k, v in fmt_c.most_common():
        print("  %-14s %d 首" % (k, v))
    br_c = Counter()
    for r in rows:
        m = re.match(r"(\d+) kbps (\w+)", r.get("码率", ""))
        br_c["%s kbps %s" % (m.group(1), m.group(2)) if m else "未知"] += 1
    print("\n[码率分布]")
    for k, v in br_c.most_common(10):
        print("  %-16s %d 首" % (k, v))
    sr_c = Counter(r.get("采样率", "") for r in rows)
    print("\n[采样率/声道]")
    for k, v in sr_c.most_common():
        print("  %-16s %d 首" % (k, v))
    cover_n = sum(1 for r in rows if r.get("封面") not in ("无", None))
    print("\n[封面] 有 %d 首 / 无 %d 首" % (cover_n, len(rows) - cover_n))
    lyr_n = sum(1 for r in rows if r.get("歌词") not in ("无", None))
    print("[歌词] 有 %d 首 / 无 %d 首" % (lyr_n, len(rows) - lyr_n))

    sev_c = Counter(i[0] for i in issues)
    print("\n[问题汇总] 严重 %d / 警告 %d / 建议 %d / 提示 %d，合计 %d" %
          (sev_c["严重"], sev_c["警告"], sev_c["建议"], sev_c["提示"], len(issues)))
    kind_c = Counter(i[1] for i in issues)
    for k, v in kind_c.most_common():
        print("  %-6s %d 条" % (k, v))

    for sev in ("严重", "警告"):
        sel = [i for i in issues if i[0] == sev]
        if sel:
            print("\n【%s】%d 条（最多显示 25 条）" % (sev, len(sel)))
            for s, k, n, d in sel[:25]:
                print("  %s | %s" % (n[:46], d[:60]))
            if len(sel) > 25:
                print("  ... 其余 %d 条见 CSV" % (len(sel) - 25))

    with open(report, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["级别", "类别", "文件", "问题描述"])
        w.writerows(issues)
        w.writerow([])
        w.writerow(["— 明细 —"])
        cols = ["文件", "格式", "码率", "采样率", "大小MB", "标题", "艺人", "专辑",
                "音轨", "年份", "封面", "歌词"]
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c, "") for c in cols])
    print("\nCSV 报告：%s" % report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
