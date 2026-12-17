#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lrc2uslt.py — 把同名 .lrc 歌词去时间轴后写入 mp3 的 ID3v2.3 USLT 帧。

iPod（classic / nano 等带屏幕机型）读取的是标签里的 USLT「无时间轴歌词」，
而不是音频旁边的 .lrc 文件，所以必须做这一步转换。

用法：
    python lrc2uslt.py "D:\\ipod-work\\mp3"
    python lrc2uslt.py "D:\\ipod-work\\mp3" --dry-run
    python lrc2uslt.py "D:\\ipod-work\\mp3" --report "D:\\ipod-work\\报告.csv"

特性：
    - 自动识别 lrc 编码：UTF-8(BOM) / UTF-8 / GB18030 / UTF-16
    - 去除 [mm:ss.xx] 时间轴与 [ti:] [ar:] [al:] [by:] [offset:] 等元数据行
    - 写入 ID3v2.3 + UTF-16（iPod 对 2.4 + UTF-8 的中文支持不稳）
    - 顺带报告时长 < 60 秒的文件（网易云 30 秒试听片段）
    - 只改标签，不动音频数据；--dry-run 可先空跑
"""

import argparse
import csv
import re
import sys
from pathlib import Path

try:
    from mutagen.id3 import ID3, ID3NoHeaderError, USLT
    from mutagen.mp3 import MP3
except ImportError:
    sys.exit("缺少依赖 mutagen，请先执行：python -m pip install mutagen")

# 一行里可能出现多个时间戳：[01:23.45][02:10.11]歌词
TS_RE = re.compile(r"\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]")
# 元数据行：[ti:标题] [ar:歌手] [al:专辑] [by:制作] [offset:0] 等
META_RE = re.compile(r"^\[(ti|ar|al|au|by|offset|re|ve|length|tool|kana):.*\]$", re.I)

ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "utf-16")
PREVIEW_SECONDS = 60.0


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def to_plain_lyrics(lrc: str) -> str:
    """去掉时间轴与元数据，保留纯文本行序。"""
    lines = []
    for line in lrc.splitlines():
        line = line.strip()
        if not line or META_RE.match(line):
            continue
        line = TS_RE.sub("", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def index_lrc(root: Path) -> dict:
    """建立 {小写无后缀绝对路径: lrc 实际路径}，兼容 .LRC 大写后缀。"""
    table = {}
    for p in root.rglob("*"):
        if p.is_file() and p.suffix.lower() == ".lrc":
            key = str(p.with_suffix("")).lower()
            table[key] = p
    return table


def main() -> int:
    ap = argparse.ArgumentParser(description="把同名 lrc 写入 mp3 的 USLT 帧")
    ap.add_argument("path", help="mp3 所在目录（会递归）")
    ap.add_argument("--dry-run", action="store_true", help="只统计不写入")
    ap.add_argument("--keep", action="store_true", help="保留已有 USLT，只补缺失的")
    ap.add_argument("--lang", default="chi", help="USLT 语言码，默认 chi")
    ap.add_argument("--report", help="可选：导出 CSV 报告路径")
    args = ap.parse_args()

    root = Path(args.path).expanduser().resolve()
    if not root.is_dir():
        print(f"目录不存在：{root}")
        return 2

    lrc_map = index_lrc(root)
    mp3s = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".mp3")
    if not mp3s:
        print(f"在 {root} 下没有找到 mp3")
        return 1

    written = skipped = no_lrc = empty_lyr = failed = 0
    previews, missing = [], []

    for p in mp3s:
        dur = None
        try:
            dur = MP3(str(p)).info.length
        except Exception:
            pass
        if dur is not None and dur < PREVIEW_SECONDS:
            previews.append((p, dur))

        lrc = lrc_map.get(str(p.with_suffix("")).lower())
        if lrc is None:
            no_lrc += 1
            missing.append(p)
            continue
        lyrics = to_plain_lyrics(read_text(lrc))
        if not lyrics:
            empty_lyr += 1
            continue

        if args.dry_run:
            written += 1
            continue

        try:
            try:
                tag = ID3(str(p))
            except ID3NoHeaderError:
                tag = ID3()

            if args.keep and tag.getall("USLT"):
                skipped += 1
                continue

            tag.delall("USLT")
            tag.add(USLT(encoding=1, lang=args.lang, desc="", text=lyrics))
            # v2_version=3 会把既有的 2.4 标签一并降级，避免 iPod 中文乱码
            tag.save(str(p), v2_version=3)
            written += 1
        except Exception as e:  # 权限、文件锁、损坏文件
            failed += 1
            print(f"  写入失败 {p.name}: {e}")

    mode = "空跑（未写入）" if args.dry_run else "实际写入"
    print()
    print(f"扫描目录：{root}")
    print(f"模式    ：{mode}")
    print(f"mp3 总数：{len(mp3s)}")
    print(f"写入成功：{written}")
    if args.keep:
        print(f"已存在跳过：{skipped}")
    print(f"缺 lrc  ：{no_lrc}")
    print(f"歌词为空：{empty_lyr}")
    if failed:
        print(f"写入失败：{failed}")

    if previews:
        print(f"\n疑似试听片段（时长 < {int(PREVIEW_SECONDS)} 秒，建议剔除）：{len(previews)}")
        for p, d in previews[:15]:
            print(f"  {d:5.1f}s  {p.name}")
        if len(previews) > 15:
            print(f"  ... 其余 {len(previews) - 15} 个见报告")

    if missing and len(missing) <= 15:
        print(f"\n无同名 lrc 的文件：")
        for p in missing:
            print(f"  {p.name}")

    if args.report:
        rp = Path(args.report).expanduser()
        rp.parent.mkdir(parents=True, exist_ok=True)
        with open(rp, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["文件名", "相对路径", "时长秒", "状态"])
            lyr_set = {str(p.with_suffix("")).lower() for p in missing}
            for p in mp3s:
                try:
                    d = MP3(str(p)).info.length
                    d = f"{d:.1f}"
                except Exception:
                    d = ""
                if str(p.with_suffix("")).lower() in lyr_set:
                    st = "缺 lrc"
                elif d and float(d) < PREVIEW_SECONDS:
                    st = "疑似试听片段"
                else:
                    st = "正常"
                w.writerow([p.name, str(p.relative_to(root)), d, st])
        print(f"\n报告已导出：{rp}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
