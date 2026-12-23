#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""netease_order.py —— 把「网易云歌单里的偏好顺序」批量套到本地曲库 / 播放列表。

核心解决的问题
--------------
网易云里你排好的顺序，导出来只是一串「歌名 + 歌手」。本地曲库的文件名、标签
未必对得上，顺序也就无从谈起。本脚本做三件事：

1. 读顺序清单（txt / csv / tsv / json / m3u8 五种来源都吃）；
2. 扫描本地曲库，按「标题 + 歌手 + 时长」三级匹配，给出置信度和未匹配清单；
3. 按偏好顺序产出 M3U8 播放列表，并可选产出「文件名加序号前缀」的改名计划
   （让按文件名排序的同步流程也得到同一顺序）。

不改音频数据、不改标签。除改名模式外不写曲库。

用法
----
    python netease_order.py --order 顺序.csv --music "D:\\Music" --out "D:\\out"
    python netease_order.py --order 顺序.txt --music "D:\\Music" --out "D:\\out" --rename-prefix
    python netease_order.py --order 顺序.csv --music "D:\\Music" --out "D:\\out" --apply-rename

退出码：0 全部匹配；2 存在未匹配项（其余情况为 1，表示参数或环境错误）。
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from _env import load_env  # noqa: E402
from _exclusions import PUNCT_RE, load_exclusions, matches_exclusion, normalize_match_text  # noqa: E402

try:
    from mutagen import File as MutagenFile
except ImportError:
    sys.stderr.write("缺少 mutagen：pip install mutagen\n")
    raise SystemExit(1)

AUDIO_EXTS = {".mp3", ".m4a", ".flac", ".wav", ".aac", ".ogg", ".wma", ".aiff", ".aif", ".alac", ".opus"}
TITLE_KEYS = ("TIT2", "title", "\xa9nam", "TITLE")
ARTIST_KEYS = ("TPE1", "artist", "\xa9ART", "ARTIST", "albumartist", "ALBUMARTIST")
ALBUM_KEYS = ("TALB", "album", "\xa9alb", "ALBUM")

# 匹配时忽略的噪声括号内容（现场版、feat. 之类），只在“严格匹配失败”时启用
NOISE_RE = re.compile(r"[\(\（\[\【](?:feat\.?|ft\.?|with|live|remaster(?:ed)?|remix|demo|"
                      r"现场|伴唱|翻自|cover)[^\)\）\]\】]*[\)\）\]\】]", re.I)
BRACKET_RE = re.compile(r"[\(\（\[\【][^\)\）\]\】]*[\)\）\]\】]")
# 行首的「12. 」「03、」这类序号；后面紧跟数字则不剥（避免吃掉 "3.5 Hours" / "1984"）
INDEX_PREFIX_RE = re.compile(r"^\s*\d{1,3}[.、)．]\s*(?!\d)")


# ---------------------------------------------------------------- 文本归一化

def nfkc(s: str) -> str:
    """全角转半角、兼容字符统一（ＢＥＹＯＮＤ → BEYOND）。"""
    return unicodedata.normalize("NFKC", s or "")


def norm(s: str) -> str:
    """强归一：小写、去标点、去所有括号内容。用于宽松比较。"""
    s = BRACKET_RE.sub(" ", nfkc(s)).lower()
    return PUNCT_RE.sub("", s)


def norm_keep_brackets(s: str) -> str:
    """弱归一：保留括号（区分 Live / Remix 版本）。"""
    return normalize_match_text(s)


def split_artists(s: str) -> list[str]:
    parts = re.split(r"\s*(?:/|&|,|，|、|;|；|\bfeat\.?\b|\bft\.?\b|\bwith\b)\s*", nfkc(s or ""), flags=re.I)
    return [norm(p) for p in parts if norm(p)]


# ---------------------------------------------------------------- 数据结构

@dataclass
class Want:
    """顺序清单里的一条：我想要这一首。"""
    idx: int
    title: str
    artist: str = ""
    album: str = ""
    duration: float | None = None
    source: str = ""


@dataclass
class Track:
    """本地曲库里的一个音频文件。"""
    path: Path
    rel: str
    title: str
    artist: str
    album: str
    duration: float
    _nt: str = field(default="", repr=False)
    _na: str = field(default="", repr=False)

    def __post_init__(self):
        self._nt = norm_keep_brackets(self.title)
        self._na = norm(self.artist)


# ---------------------------------------------------------------- 读取顺序清单

def _split_pair(line: str) -> tuple[str, str]:
    """把 '歌名 - 歌手' / '歌名\\t歌手' / '歌手 - 歌名' 尽量拆成 (标题, 歌手)。"""
    for sep in ("\t", " - ", " – ", " — ", "|", ","):
        if sep in line:
            left, right = line.split(sep, 1)
            return left.strip(), right.strip()
    return line.strip(), ""


def read_order(path: Path) -> list[Want]:
    suffix = path.suffix.lower()
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    wants: list[Want] = []

    if suffix in (".json",):
        data = json.loads(raw)
        rows = _json_rows(data)
        for i, r in enumerate(rows, 1):
            wants.append(Want(i, r.get("title", ""), r.get("artist", ""),
                              r.get("album", ""), r.get("duration"), source="json"))
        return [w for w in wants if w.title]

    if suffix in (".csv", ".tsv"):
        dialect = "excel-tab" if suffix == ".tsv" else "excel"
        rows = list(csv.reader(raw.splitlines(), dialect=dialect))
        if not rows:
            return []
        header = [c.strip().lower() for c in rows[0]]
        ti = _pick(header, ("title", "name", "song", "歌名", "歌曲", "曲名", "音乐标题"))
        ai = _pick(header, ("artist", "artists", "singer", "歌手", "艺人", "演唱者"))
        al = _pick(header, ("album", "专辑"))
        di = _pick(header, ("duration", "length", "时长", "时间"))
        body = rows[1:] if ti is not None else rows
        for i, row in enumerate(body, 1):
            if not row:
                continue
            if ti is not None:
                t = row[ti] if ti < len(row) else ""
                a = row[ai] if ai is not None and ai < len(row) else ""
                b = row[al] if al is not None and al < len(row) else ""
                d = _to_sec(row[di]) if di is not None and di < len(row) else None
            else:
                t, a = _split_pair(",".join(row))
                b, d = "", None
            wants.append(Want(i, t.strip(), a.strip(), b.strip(), d, source="csv"))
        return [w for w in wants if w.title]

    if suffix in (".m3u", ".m3u8"):
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            p = Path(line)
            if " - " in p.stem:
                t, a = _split_pair(p.stem)
            else:
                t, a = p.stem, ""
            wants.append(Want(len(wants) + 1, t, a, p.parent.name, None, source="m3u"))
        return wants

    # 纯文本：每行一首
    for line in raw.splitlines():
        line = INDEX_PREFIX_RE.sub("", line.strip())
        if not line or line.startswith("#"):
            continue
        t, a = _split_pair(line)
        wants.append(Want(len(wants) + 1, t, a, "", None, source="txt"))
    return [w for w in wants if w.title]


def _pick(header: list[str], names) -> int | None:
    for n in names:
        if n in header:
            return header.index(n)
    return None


def _to_sec(v: str) -> float | None:
    v = (v or "").strip()
    if not v:
        return None
    if ":" in v:
        parts = [float(x) for x in v.split(":")]
        sec = 0.0
        for p in parts:
            sec = sec * 60 + p
        return sec
    try:
        return float(v)
    except ValueError:
        return None


def _json_rows(data) -> list[dict]:
    """兼容网易云 API 的几种形状，也兼容自定义的 [{title, artist}]。"""
    if isinstance(data, dict):
        for key in ("songs", "tracks", "playlist"):
            if key in data:
                inner = data[key]
                if isinstance(inner, dict) and "tracks" in inner:
                    inner = inner["tracks"]
                return _json_rows(inner)
        return [_flat_song(data)]
    if isinstance(data, list):
        out = []
        for item in data:
            if isinstance(item, dict):
                out.append(_flat_song(item))
            elif isinstance(item, str):
                t, a = _split_pair(item)
                out.append({"title": t, "artist": a})
        return out
    return []


def _flat_song(song: dict) -> dict:
    if "title" in song or "name" not in song:
        return {
            "title": song.get("title", ""),
            "artist": song.get("artist", "") or song.get("artists", ""),
            "album": song.get("album", ""),
            "duration": song.get("duration"),
        }
    ar = song.get("ar") or song.get("artists") or []
    if isinstance(ar, list):
        artist = "/".join(a.get("name", "") if isinstance(a, dict) else str(a) for a in ar)
    else:
        artist = str(ar)
    al = song.get("al") or song.get("album") or ""
    if isinstance(al, dict):
        al = al.get("name", "")
    dt = song.get("dt") or song.get("duration")
    dur = dt / 1000 if isinstance(dt, (int, float)) and dt > 10000 else dt
    return {"title": song.get("name", ""), "artist": artist, "album": al, "duration": dur}


# ---------------------------------------------------------------- 扫描曲库

def read_meta(fp: Path) -> Track | None:
    try:
        f = MutagenFile(str(fp), easy=False)
    except Exception:
        return None
    if f is None or getattr(f, "info", None) is None:
        return None
    tags = f.tags or {}
    title = _tag(tags, TITLE_KEYS) or fp.stem
    artist = _tag(tags, ARTIST_KEYS)
    album = _tag(tags, ALBUM_KEYS)
    return Track(fp, "", title, artist, album, float(getattr(f.info, "length", 0.0) or 0.0))


def _tag(tags, keys) -> str:
    for k in keys:
        try:
            v = tags.get(k)
        except Exception:
            v = None
        if not v:
            continue
        if isinstance(v, list):
            v = v[0]
        return str(v)
    return ""


def scan_library(root: Path) -> list[Track]:
    out: list[Track] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            fp = Path(dirpath) / name
            if fp.suffix.lower() not in AUDIO_EXTS:
                continue
            t = read_meta(fp)
            if t:
                try:
                    t.rel = str(fp.relative_to(root)).replace("\\", "/")
                except ValueError:
                    t.rel = str(fp)
                out.append(t)
    return out


# ---------------------------------------------------------------- 匹配

def score(want: Want, trk: Track, duration_slack: float) -> tuple[float, str]:
    """返回 (分数0~1, 方式说明)。分数 <0.60 视为不可用。

    纯文本清单里「A - B」既可能是「歌名 - 歌手」，也可能是「歌手 - 歌名」
    （网易云复制出来的就是后者）。这里两种解释都试，取高分。
    """
    best = score_one(want.title, want.artist, want.duration, trk, duration_slack)
    if want.artist:
        alt = score_one(want.artist, want.title, want.duration, trk, duration_slack)
        if alt[0] > best[0]:
            best = (alt[0], alt[1] + "（按歌手-歌名解读）")
    return best


def score_one(title: str, artist: str, duration: float | None,
              trk: Track, duration_slack: float) -> tuple[float, str]:
    wt, wa = norm_keep_brackets(title), norm(artist)
    wt_loose, wa_set = norm(title), set(split_artists(artist))
    nt, na = trk._nt, trk._na
    title_ratio = difflib.SequenceMatcher(None, wt, nt).ratio()

    dur_ok = True
    if duration and trk.duration:
        dur_ok = abs(duration - trk.duration) <= max(duration_slack, duration * 0.04)

    artist_hit = bool(wa_set & set(split_artists(trk.artist))) if wa_set else False

    if wt == nt and artist_hit and dur_ok:
        return 1.0, "标题+歌手+时长全中"
    if wt == nt and artist_hit:
        return 0.94, "标题+歌手中"
    if wt_loose == norm(trk.title) and artist_hit and dur_ok:
        return 0.92, "标题+歌手（忽略括号版本）"
    if wt == nt and dur_ok and not wa_set:
        return 0.88, "仅标题+时长"
    if wt == nt and not dur_ok:
        return 0.80, "标题同但时长不符"
    if title_ratio >= 0.92 and artist_hit:
        return 0.85 * title_ratio + 0.10, "标题近似+歌手中"
    if title_ratio >= 0.92 and (dur_ok if duration else True):
        return 0.80 * title_ratio, "标题近似"
    if title_ratio >= 0.75 and artist_hit and dur_ok:
        return 0.72 * title_ratio, "标题弱近似+歌手+时长"
    return title_ratio * 0.5, "弱"


def match(wants: list[Want], tracks: list[Track], threshold: float, duration_slack: float):
    used: set[int] = set()
    results = []
    for w in wants:
        best_i, best_s, best_how = -1, 0.0, "未匹配"
        for i, t in enumerate(tracks):
            if i in used:
                continue
            s, how = score(w, t, duration_slack)
            if s > best_s:
                best_i, best_s, best_how = i, s, how
        if best_i >= 0 and best_s >= threshold:
            used.add(best_i)
            results.append((w, tracks[best_i], best_s, best_how))
        else:
            results.append((w, None, best_s, "未匹配"))
    return results


# ---------------------------------------------------------------- 输出

def write_m3u8(path: Path, rows, out_dir: Path, absolute: bool):
    lines = ["#EXTM3U"]
    for w, t, _s, _h in rows:
        if t is None:
            continue
        dur = int(round(t.duration or w.duration or 0))
        lines.append(f"#EXTINF:{dur},{t.artist} - {t.title}")
        if absolute:
            lines.append(str(t.path))
        else:
            try:
                lines.append(Path(os.path.relpath(t.path, out_dir)).as_posix())
            except ValueError:
                lines.append(str(t.path))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_report(path: Path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        wtr = csv.writer(fh)
        wtr.writerow(["序号", "期望曲名", "期望歌手", "匹配文件", "匹配方式", "置信度", "偏差(秒)", "备注"])
        for w, t, s, how in rows:
            dev = ""
            if t is not None and w.duration:
                dev = f"{abs(w.duration - t.duration):.1f}"
            note = ""
            if t is None:
                note = "曲库里找不到，未写入播放列表"
            elif s < 0.85:
                note = "低置信，请人工确认"
            wtr.writerow([w.idx, w.title, w.artist, t.rel if t else "", how,
                          f"{s:.2f}", dev, note])


def write_rename_plan(path: Path, rows, width: int = 4):
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        wtr = csv.writer(fh)
        wtr.writerow(["新序号", "当前路径", "目标文件名", "状态"])
        n = 0
        for w, t, _s, _h in rows:
            if t is None:
                continue
            n += 1
            new = f"{n:0{width}d}_{t.path.name}"
            wtr.writerow([new, t.rel, new, "计划"])
    return n


def apply_rename(rows, width: int = 4, log=print):
    """按偏好顺序给文件加序号前缀。两段式改名，避免目标名互撞。"""
    staged = []
    n = 0
    for _w, t, _s, _h in rows:
        if t is None:
            continue
        n += 1
        staged.append((t.path, t.path.with_name(f"~tmp{n:0{width}d}_{t.path.name}")))
    for src, tmp in staged:
        src.rename(tmp)
    done = 0
    for i, (_src, tmp) in enumerate(staged, 1):
        final = tmp.with_name(tmp.name.replace(f"~tmp{i:0{width}d}_", f"{i:0{width}d}_", 1))
        tmp.rename(final)
        done += 1
    log(f"已重命名 {done} 个文件")
    return done


# ---------------------------------------------------------------- 主流程

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把网易云歌单顺序批量套到本地曲库")
    ap.add_argument("--order", required=True, help="顺序清单：txt / csv / tsv / json / m3u8")
    ap.add_argument("--music", required=True, help="音乐根目录（递归扫描）")
    ap.add_argument("--out", default=".", help="输出目录")
    ap.add_argument("--name", default="偏好顺序.m3u8", help="播放列表文件名")
    ap.add_argument("--threshold", type=float, default=0.80, help="匹配分数下限，默认 0.80")
    ap.add_argument("--duration-slack", type=float, default=2.0, help="时长容差秒，默认 2")
    ap.add_argument("--absolute", action="store_true", help="M3U8 写绝对路径")
    ap.add_argument("--rename-prefix", action="store_true", help="额外输出改名计划 CSV")
    ap.add_argument("--apply-rename", action="store_true", help="按顺序真正重命名文件（谨慎）")
    ap.add_argument("--exclude-file", default="", help="排除曲目清单文件（优先于 .env 的 IPOD_EXCLUDED_FILE）")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)

    order_path, music_root = Path(a.order), Path(a.music)
    out_dir = Path(a.out)
    for p, label in ((order_path, "顺序清单"), (music_root, "音乐目录")):
        if not p.exists():
            sys.stderr.write(f"{label}不存在：{p}\n")
            return 1

    load_env()
    exclude_raw = a.exclude_file.strip() or os.environ.get("IPOD_EXCLUDED_FILE", "").strip()
    try:
        exclude_rules = load_exclusions(Path(exclude_raw) if exclude_raw else None)
    except OSError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    out_dir.mkdir(parents=True, exist_ok=True)

    wants = read_order(order_path)
    if not wants:
        sys.stderr.write("顺序清单里没解析出任何曲目，检查文件格式。\n")
        return 1

    if exclude_rules:
        kept: list[Want] = []
        excluded = 0
        for w in wants:
            if matches_exclusion(exclude_rules, w.title, w.artist):
                excluded += 1
            else:
                kept.append(w)
        wants = kept
        if excluded and not a.quiet:
            print(f"已按排除清单过滤：{excluded} 首")
        if not wants:
            if not a.quiet:
                print("全部曲目均被排除清单过滤，未生成播放列表。")
            return 0

    tracks = scan_library(music_root)
    if not tracks:
        sys.stderr.write(f"音乐目录里没找到音频文件：{music_root}\n")
        return 1

    rows = match(wants, tracks, a.threshold, a.duration_slack)
    ok = [r for r in rows if r[1] is not None]
    missing = [r for r in rows if r[1] is None]
    low = [r for r in ok if r[2] < 0.85]

    m3u = out_dir / a.name
    write_m3u8(m3u, rows, out_dir, a.absolute)
    rep = out_dir / "匹配报告.csv"
    write_report(rep, rows)

    if not a.quiet:
        print(f"顺序清单：{len(wants)} 首   曲库：{len(tracks)} 个文件")
        print(f"匹配成功：{len(ok)}   未匹配：{len(missing)}   低置信：{len(low)}")
        print(f"播放列表：{m3u}")
        print(f"匹配报告：{rep}")
        if missing:
            print("\n未匹配（前 15 条）：")
            for w, _t, s, _h in missing[:15]:
                print(f"  {w.idx:>3}. {w.title}  —  {w.artist}   最高分 {s:.2f}")
            if len(missing) > 15:
                print(f"  …… 其余 {len(missing) - 15} 条见匹配报告")
        if low:
            print("\n低置信（建议人工确认，前 10 条）：")
            for w, t, s, _h in low[:10]:
                print(f"  {w.idx:>3}. {w.title} -> {t.rel}  ({s:.2f})")

    if a.rename_prefix or a.apply_rename:
        plan = out_dir / "改名计划.csv"
        n = write_rename_plan(plan, rows)
        print(f"改名计划：{plan}（{n} 个文件）")
        if a.apply_rename:
            apply_rename(rows)

    return 0 if not missing else 2


if __name__ == "__main__":
    raise SystemExit(main())
