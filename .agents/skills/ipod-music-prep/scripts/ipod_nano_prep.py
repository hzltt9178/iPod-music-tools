#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ipod_nano_prep.py — 网易云音源 → iPod nano 5（16GB）可播放 MP3。

职责：把 .ncm 或 .mp3/.flac + 同名 .lrc 的散装音乐，转成 iPod 能正确显示的 mp3：
    · 音频：libmp3lame，44.1/48 kHz，≤320 kbps，CBR（已合规的 mp3 直接复用，不二次有损）
    · 标签：ID3v2.3 + UTF-16，标题/艺人/专辑/专辑艺人/音轨/碟号/年份/流派/作曲
    · 封面：APIC type=3（front cover），≤600×600 JPEG，<400 KB
    · 歌词：USLT 纯文本（iPod 只读内嵌歌词，不读外部 .lrc）
    · 归档：<输出目录>/<专辑>/<NN> - <曲名>.mp3，逐首校验后出一份 CSV 报告

用法见 --help，或同目录 SKILL.md。
"""

from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

try:
    from mutagen.flac import FLAC
    from mutagen.id3 import (APIC, ID3, ID3NoHeaderError, TALB, TCOM, TCON,
                             TCMP, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, USLT)
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4
    from mutagen.wave import WAVE
except ImportError:
    sys.exit("缺少依赖 mutagen。请执行：<python> -m pip install mutagen")

APP = "iPod nano 预处理器"
VER = "1.1"

NCM_EXT = ".ncm"
SRC_AUDIO_EXTS = {".mp3", ".flac", ".m4a", ".wav"}
TARGET_SR = (32000, 44100, 48000)      # iPod 全系支持，44.1 最稳
MAX_BITRATE = 320000                   # iPod nano 5 上限
COVER_MAX_SIDE = 600
COVER_MAX_BYTES = 400 * 1024
DUR_TOL = 2.5                          # 转码后时长允许偏差（秒）

COVER_STEMS = ("cover", "folder", "front", "album", "albumart", "artwork", "封面", "专辑封面")
COVER_EXTS = (".jpg", ".jpeg", ".png")

TS_RE = re.compile(r"\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]")
META_RE = re.compile(r"^\[(ti|ar|al|au|by|offset|re|ve|length|tool|kana|id):.*\]$", re.I)
QRC_RE = re.compile(r"^\[\d+,\d+\]")
DUP_RE = re.compile(r"\s*\(\d+\)$")
POLLUTED = '{"t":'
COLON_RE = re.compile(r"^([^:：∶︰﹕]{1,60})[:：∶︰﹕]")
# 制作人员信息的关键词（宁可少删，不能误删歌词正文）
# 注意：英文歌词里存在 "Man:" "Passerby:" "Police:" 这类对白行，
# 所以不能用「任何短前缀 + 冒号」这种宽松规则，必须靠具体术语判定。
META_KEYS = (
    "作词", "作曲", "编曲", "制作", "监制", "混音", "母带", "录音", "音频助理",
    "和声", "吉他", "贝斯", "低音", "鼓", "键盘", "钢琴", "弦乐", "萨克斯",
    "打击乐", "指挥", "人声", "演唱", "出品", "发行", "统筹", "企划", "宣发",
    "专辑", "chorus", "writers", "composer", "lyrics", "arranger", "producer",
    "vocals", "drums", "bass", "guitar", "piano", "strings", "engineer",
    "mixed", "mastered", "recorded", "a&r",
)
META_EXACT = {"词", "曲", "词曲", "op", "sp"}
# 少数元信息行没写冒号（如「混音 奇哥」「录音室112F Recording Studio」）。
# 仅对这类几乎不会出现在歌词正文中的强标识词做行首匹配，并限制行长。
STRONG_META = ("录音室", "录音棚", "混音", "母带", "制作人", "编曲", "作词", "作曲",
               "出品", "发行", "企划", "统筹", "监制")
LYRICS_PLACEHOLDER = "纯音乐，请欣赏"
NAME_SPLIT_RE = re.compile(r"^\s*(?P<artist>.+?)\s*[-－–—]\s*(?P<title>.+?)\s*$")
LEAD_NO_RE = re.compile(r"^\s*(\d{1,2})\s*[-.、_]\s*")
BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
YEAR_RE = re.compile(r"(\d{4})")
CJK_RE = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
ITUNES_COUNTRIES = ("tw", "hk", "jp", "us")

_print_lock = threading.Lock()


def say(msg: str = ""):
    with _print_lock:
        print(msg, flush=True)


# ---------------------------------------------------------------- 基础工具

def run(cmd, timeout=600):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def read_text(p: Path) -> str:
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def safe_name(s: str, limit: int = 80) -> str:
    s = BAD_CHARS.sub("_", s or "")
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip(" .")
    return (s[:limit].rstrip(" .")) or "未分类"


def norm_key(s: str) -> str:
    s = (s or "").strip().lower()
    return re.sub(r"[\s_\-·・.,，。、:：!！?？'\"“”‘’()（）\[\]【】]", "", s)


def to_simplified(s: str) -> str:
    if not s:
        return s
    try:
        import zhconv
        return zhconv.convert(s, "zh-cn")
    except Exception:
        return s


def parse_track(s: str):
    """"3/12" / "03" / "3" → (3, 12|None)"""
    m = re.match(r"^\s*(\d{1,3})\s*(?:/\s*(\d{1,3}))?\s*$", s or "")
    if not m:
        return None, None
    return int(m.group(1)), (int(m.group(2)) if m.group(2) else None)


# ---------------------------------------------------------------- 工具定位

def find_exe(explicit, env_var, names, extra_dirs=()):
    cands = []
    if explicit:
        cands.append(Path(explicit))
    if os.getenv(env_var):
        cands.append(Path(os.environ[env_var]))
    for n in names:
        w = shutil.which(n)
        if w:
            cands.append(Path(w))
    for d in extra_dirs:
        for n in names:
            cands.append(Path(d) / n)
    # WinGet 安装的 ffmpeg 目录名带版本号，需要 glob
    local = os.getenv("LOCALAPPDATA")
    if local and names[0].startswith("ff"):
        pat = Path(local) / "Microsoft/WinGet/Packages"
        if pat.is_dir():
            for pkg in pat.glob("Gyan.FFmpeg*"):
                cands.extend(sorted(pkg.glob("*/bin/" + names[0])))
    for c in cands:
        try:
            if c and c.is_file():
                return str(c)
        except OSError:
            continue
    return ""


def _repo_root(here: Path) -> Path:
    # 位于 <repo>/.agents/skills/ipod-music-prep/scripts/ipod_nano_prep.py 时向上 4 层即仓库根
    return here.parents[3] if len(here.parents) >= 4 else here.parent


def find_ffmpeg(explicit=""):
    here = Path(__file__).resolve().parent
    repo = _repo_root(here)
    ff = find_exe(explicit, "IPOD_FFMPEG", ("ffmpeg.exe", "ffmpeg"),
                  ("C:/ffmpeg/bin", repo / "ffmpeg" / "bin"))
    if not ff:
        return "", ""
    probe = str(Path(ff).with_name(Path(ff).stem.replace("ffmpeg", "ffprobe")
                                   + Path(ff).suffix))
    if not Path(probe).is_file():
        probe = find_exe("", "IPOD_FFPROBE", ("ffprobe.exe", "ffprobe"),
                         (str(Path(ff).parent),))
    return ff, probe


def find_ncmdump(explicit=""):
    here = Path(__file__).resolve().parent
    repo = _repo_root(here)
    return find_exe(explicit, "IPOD_NCMDUMP", ("ncmdump.exe", "ncmdump"),
                    (here / "vendor", here.parent / "vendor",
                     repo / "ncmdump", repo, here))


# ---------------------------------------------------------------- 读取源素材

def probe(path: Path, ffprobe: str) -> dict:
    if not ffprobe:
        return {}
    try:
        p = run([ffprobe, "-v", "error", "-show_entries",
                 "format=duration,bit_rate:stream=codec_name,sample_rate,channels,bit_rate",
                 "-select_streams", "a:0", "-of", "json", str(path)], timeout=60)
        if p.returncode != 0:
            return {}
        d = json.loads(p.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        fmt = d.get("format") or {}
        return {
            "duration": float(fmt.get("duration") or 0),
            "codec": st.get("codec_name") or "",
            "sr": int(st.get("sample_rate") or 0),
            "ch": int(st.get("channels") or 0),
            "br": int(st.get("bit_rate") or fmt.get("bit_rate") or 0),
        }
    except Exception:
        return {}


def read_embedded_cover(path: Path):
    suf = path.suffix.lower()
    try:
        if suf == ".mp3":
            t = ID3(str(path))
            a = t.getall("APIC")
            return (a[0].data, a[0].mime) if a else (None, "")
    except Exception:
        return None, ""
    try:
        if suf == ".flac":
            f = FLAC(str(path))
            if f.pictures:
                return f.pictures[0].data, (f.pictures[0].mime or "image/jpeg")
        elif suf in (".m4a", ".mp4"):
            f = MP4(str(path))
            cov = f.tags.get("covr") if f.tags else None
            if cov:
                return bytes(cov[0]), "image/jpeg"
        elif suf == ".wav":
            f = WAVE(str(path))
            if f.tags:
                a = f.tags.getall("APIC")
                if a:
                    return a[0].data, a[0].mime
    except Exception:
        pass
    return None, ""


def read_tags(path: Path) -> dict:
    """跨格式读出统一字段；读不到的留空。"""
    out = {"title": "", "artist": "", "album": "", "album_artist": "",
           "track": None, "total": None, "disc": None, "year": "", "genre": "",
           "composer": "", "lyrics": ""}
    suf = path.suffix.lower()
    try:
        if suf == ".mp3":
            t = ID3(str(path))
            g = lambda k: str(t.get(k, "") or "").strip()
            out["title"], out["artist"] = g("TIT2"), g("TPE1")
            out["album"], out["album_artist"] = g("TALB"), g("TPE2")
            out["genre"], out["composer"] = g("TCON"), g("TCOM")
            out["track"], out["total"] = parse_track(g("TRCK"))
            out["disc"], _ = parse_track(g("TPOS"))
            m = YEAR_RE.search(g("TDRC") or g("TYER"))
            out["year"] = m.group(1) if m else ""
            us = t.getall("USLT")
            if us:
                out["lyrics"] = str(us[0].text or "")
        elif suf == ".flac":
            f = FLAC(str(path))
            d = f.tags or {}
            low = {str(k).lower(): str(v[0]) for k, v in d.items() if v}
            out["title"], out["artist"] = low.get("title", ""), low.get("artist", "")
            out["album"] = low.get("album", "")
            out["album_artist"] = low.get("albumartist", "")
            out["genre"], out["composer"] = low.get("genre", ""), low.get("composer", "")
            out["track"], out["total"] = parse_track(low.get("tracknumber", ""))
            out["disc"], _ = parse_track(low.get("discnumber", ""))
            m = YEAR_RE.search(low.get("date", ""))
            out["year"] = m.group(1) if m else ""
            out["lyrics"] = low.get("lyrics", "") or low.get("unsyncedlyrics", "")
        elif suf in (".m4a", ".mp4"):
            f = MP4(str(path))
            d = f.tags or {}
            s = lambda k: (str(d.get(k, [""])[0]) if d.get(k) else "").strip()
            out["title"], out["artist"] = s("\xa9nam"), s("\xa9ART")
            out["album"], out["album_artist"] = s("\xa9alb"), s("aART")
            out["genre"], out["composer"] = s("\xa9gen"), s("\xa9wrt")
            out["track"], out["total"] = parse_track(s("trkn"))
            out["disc"], _ = parse_track(s("disk"))
            m = YEAR_RE.search(s("\xa9day"))
            out["year"] = m.group(1) if m else ""
            lyr = d.get("\xa9lyr")
            if lyr:
                out["lyrics"] = str(lyr[0])
        elif suf == ".wav":
            f = WAVE(str(path))
            if f.tags:
                g = lambda k: str(f.tags.get(k, "") or "").strip()
                out["title"], out["artist"], out["album"] = g("TIT2"), g("TPE1"), g("TALB")
                out["track"], out["total"] = parse_track(g("TRCK"))
                us = f.tags.getall("USLT")
                if us:
                    out["lyrics"] = str(us[0].text or "")
    except Exception:
        pass
    return out


def norm_stem(name: str) -> str:
    """去扩展名、去 " (1)" 后缀、小写，用于跨目录匹配。"""
    return DUP_RE.sub("", Path(name).stem).strip().lower()


def build_lrc_index(dirs):
    """递归索引多个歌词根目录：归一化 stem → 首个 .lrc 路径。"""
    idx = {}
    for d in dirs or ():
        root = Path(d).expanduser()
        if not root.is_dir():
            continue
        try:
            for p in sorted(root.rglob("*")):
                if p.is_file() and p.suffix.lower() == ".lrc":
                    idx.setdefault(norm_stem(p.name), p)
        except OSError:
            continue
    return idx


def _search_lrc_in_dir(d: Path, src: Path):
    if not d or not d.is_dir():
        return None
    target_stem = src.stem.lower()
    target_key = norm_stem(src.name)
    for cand in (d / (src.stem + ".lrc"), d / (src.name + ".lrc")):
        if cand.is_file():
            return cand
    try:
        files = [p for p in sorted(d.iterdir())
                 if p.is_file() and p.suffix.lower() == ".lrc"]
    except OSError:
        return None
    for p in files:
        if (p.stem.lower() == target_stem
                or p.name.lower() == src.name.lower() + ".lrc"
                or norm_stem(p.name) == target_key):
            return p
    for sub in ("lyrics", "Lyrics", "歌词", "lrc"):
        sd = d / sub
        if not sd.is_dir():
            continue
        try:
            for p in sorted(sd.iterdir()):
                if (p.is_file() and p.suffix.lower() == ".lrc"
                        and (p.stem.lower() == target_stem
                             or norm_stem(p.name) == target_key)):
                    return p
        except OSError:
            continue
    return None


def find_lrc(src: Path, extra_dirs=(), lrc_index=None):
    """同名 .lrc 查找：同目录 → lyrics 子目录 → extra_dirs → lrc_index。"""
    found = _search_lrc_in_dir(src.parent, src)
    if found:
        return found
    # 一首歌 + 一个歌词的目录，直接配对（网易云单曲下载常见）
    try:
        lrcs = [p for p in src.parent.iterdir() if p.suffix.lower() == ".lrc"]
        audios = [p for p in src.parent.iterdir()
                  if p.suffix.lower() in SRC_AUDIO_EXTS or p.suffix.lower() == NCM_EXT]
        if len(lrcs) == 1 and len(audios) == 1:
            return lrcs[0]
    except OSError:
        pass
    for d in extra_dirs or ():
        try:
            dd = Path(d)
        except TypeError:
            continue
        found = _search_lrc_in_dir(dd, src)
        if found:
            return found
    if lrc_index:
        p = lrc_index.get(norm_stem(src.name))
        if p and Path(p).is_file():
            return Path(p)
    return None


def is_meta(line: str) -> bool:
    """判断是否为「作词: xxx」这类制作人员信息行。"""
    m = COLON_RE.match(line)
    if m:
        p = m.group(1).strip().lower().replace(" ", "")
        if p in META_EXACT:
            return True
        if any(k in p for k in META_KEYS):
            return True
    if len(line) <= 40 and line.startswith(STRONG_META):
        return True
    return False


def lrc_to_plain(text: str, placeholder: str = "") -> str:
    """清洗网易云混合格式 .lrc 为纯歌词（JSON 元信息 / QRC / 时间轴 / 制作人员）。

    清洗后正文为空且指定 placeholder 时返回占位文本，否则返回空串。
    """
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue

        # 1) 逐字歌词的 JSON 元信息行（解析失败直接丢弃）
        if line.startswith("{") and '"c"' in line:
            try:
                obj = json.loads(line)
                segs = obj.get("c") or []
                line = "".join(
                    s.get("tx", "") for s in segs if isinstance(s, dict)
                ).strip()
            except (ValueError, TypeError):
                continue
            if not line:
                continue
        elif line.startswith("{"):
            # 其它 JSON 行绝不写入 USLT
            continue

        # 2) QRC 逐字行 [起始,时长]文本(字起,字长)
        if QRC_RE.match(line):
            line = QRC_RE.sub("", line)
            line = re.sub(r"\(\d+,\d+\)", "", line).strip()

        # 3) LRC 头标签与标准/逐字时间轴
        if META_RE.match(line):
            continue
        line = TS_RE.sub("", line)
        line = re.sub(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>", "", line)
        line = line.strip()
        if not line:
            continue

        # 4) 过滤作词/作曲等制作人员信息（不误删英文对白）
        if is_meta(line):
            continue

        # 只压掉紧邻的重复行，不动副歌重复
        if out and out[-1] == line:
            continue
        out.append(line)

    result = "\n".join(out)
    if not result and placeholder:
        return placeholder
    return result


# ---------------------------------------------------------------- 封面处理

def read_img_side(data: bytes):
    """不依赖 Pillow 读 JPEG/PNG 尺寸。"""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            w = int.from_bytes(data[16:20], "big")
            h = int.from_bytes(data[20:24], "big")
            return w, h
        if data[:2] == b"\xff\xd8":
            i, n = 2, len(data)
            while i < n - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                m = data[i + 1]
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB):
                    h = int.from_bytes(data[i + 5:i + 7], "big")
                    w = int.from_bytes(data[i + 7:i + 9], "big")
                    return w, h
                if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7:
                    i += 2
                    continue
                i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    except Exception:
        pass
    return 0, 0


def normalize_cover(ffmpeg: str, data: bytes, tmpdir: Path):
    """统一成 ≤600×600 的 JPEG；已合规的原样返回。返回 (bytes, mime) 或 (None, "")。"""
    if not data:
        return None, ""
    w, h = read_img_side(data)
    is_jpg = data[:2] == b"\xff\xd8"
    if is_jpg and w and h and max(w, h) <= COVER_MAX_SIDE and len(data) <= COVER_MAX_BYTES:
        return data, "image/jpeg"
    if not ffmpeg:
        return data, ("image/jpeg" if is_jpg else "image/png")

    tmpdir.mkdir(parents=True, exist_ok=True)
    src = tmpdir / (hashlib.md5(data).hexdigest() + (".png" if data[:4] == b"\x89PNG" else ".jpg"))
    if not src.is_file():
        src.write_bytes(data)
    for q in (4, 6, 8):
        dst = tmpdir / (src.stem + f"_q{q}.jpg")
        vf = []
        if w and h and max(w, h) > COVER_MAX_SIDE:
            vf = ["-vf", f"scale={COVER_MAX_SIDE}:{COVER_MAX_SIDE}:"
                         "force_original_aspect_ratio=decrease:flags=lanczos"]
        p = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
                 *vf, "-frames:v", "1", "-pix_fmt", "yuvj420p", "-q:v", str(q), str(dst)],
                timeout=120)
        if p.returncode == 0 and dst.is_file() and dst.stat().st_size > 512:
            if dst.stat().st_size <= COVER_MAX_BYTES or q == 8:
                return dst.read_bytes(), "image/jpeg"
    return (data, "image/jpeg") if is_jpg else (None, "")


def find_local_cover(src: Path, album: str, extra_dirs=()):
    """同目录 cover/folder/album 命名的图，或与专辑同名的图；找不到再查 extra_dirs。"""
    dirs = [src.parent]
    for d in extra_dirs or ():
        try:
            dd = Path(d)
        except TypeError:
            continue
        if dd not in dirs:
            dirs.append(dd)
    for d in dirs:
        try:
            files = [p for p in d.iterdir() if p.is_file()]
        except OSError:
            continue
        imgs = [p for p in files if p.suffix.lower() in COVER_EXTS]
        for stem in COVER_STEMS:
            for p in imgs:
                if p.stem.lower() == stem:
                    return p
        if album:
            k = norm_key(album)
            for p in imgs:
                if norm_key(p.stem) == k:
                    return p
        if len(imgs) == 1:
            return imgs[0]
    return None


def audio_md5(path: Path) -> str:
    """对跳过 ID3v2 头（含可选 footer）与尾部 ID3v1 后的音频字节流算 MD5。"""
    h = hashlib.md5()
    size = path.stat().st_size
    start = 0
    with open(path, "rb") as f:
        head = f.read(10)
        if len(head) == 10 and head[:3] == b"ID3":
            sz = (((head[6] & 0x7F) << 21) | ((head[7] & 0x7F) << 14)
                  | ((head[8] & 0x7F) << 7) | (head[9] & 0x7F))
            start = 10 + sz + (10 if (head[5] & 0x10) else 0)
        end = size
        if size >= 128:
            f.seek(size - 128)
            if f.read(3) == b"TAG":
                end = size - 128
        if end < start:
            end = start
        f.seek(start)
        remaining = end - start
        while remaining > 0:
            chunk = f.read(min(1024 * 1024, remaining))
            if not chunk:
                break
            h.update(chunk)
            remaining -= len(chunk)
    return h.hexdigest()


class CoverFetcher:
    """Apple Music / iTunes 搜索接口补封面（无 key，按专辑名缓存）。"""

    def __init__(self, cache_dir: Path, timeout=10):
        self.dir = cache_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.map_path = self.dir / "cover_index.json"
        try:
            self.index = json.loads(self.map_path.read_text(encoding="utf-8"))
        except Exception:
            self.index = {}
        self.meta_path = self.dir / "track_meta_index.json"
        try:
            self.track_meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except Exception:
            self.track_meta = {}
        self.lock = threading.Lock()
        self.requests = 0
        self.hits = 0

    def _get(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return r.read()

    def _search(self, term, entity):
        for c in ITUNES_COUNTRIES:
            qs = urllib.parse.urlencode({"term": term, "media": "music",
                                         "entity": entity, "limit": 6, "country": c})
            try:
                data = self._get(f"https://itunes.apple.com/search?{qs}")
                with self.lock:
                    self.requests += 1
                items = json.loads(data.decode("utf-8", "replace")).get("results") or []
                if items:
                    return items
            except Exception:
                continue
        return []

    @staticmethod
    def _sim(s):
        return norm_key(to_simplified(s or ""))

    @classmethod
    def _near(cls, a, b, thr=0.8):
        a, b = cls._sim(a), cls._sim(b)
        if not a or not b:
            return False
        if a == b or (len(a) >= 4 and (a in b or b in a)):
            return True
        return difflib.SequenceMatcher(None, a, b).ratio() >= thr

    def fetch(self, artist: str, album: str, title: str):
        key = f"{norm_key(artist)}|{norm_key(album) or norm_key(title)}"
        if not key.strip("|"):
            return None, ""
        with self.lock:
            rec = self.index.get(key)
        if rec:
            # 兼容旧格式（字符串路径）与新格式（dict）
            path_str = rec.get("cover") if isinstance(rec, dict) else rec
            p = Path(path_str) if path_str else None
            if p and p.is_file():
                with self.lock:
                    self.hits += 1
                return p.read_bytes(), "cache"

        url, src = "", ""
        # 先按专辑找（同专辑封面一致），再按单曲兜底
        if album:
            for it in self._search(f"{artist} {album}".strip(), "album"):
                if self._near(it.get("artistName", ""), artist, 0.7) and \
                        self._near(it.get("collectionName", ""), album):
                    url, src = (it.get("artworkUrl100") or ""), "itunes-album"
                    break
        if not url:
            for it in self._search(f"{artist} {title}".strip(), "song"):
                if self._near(it.get("trackName", ""), title) and \
                        self._near(it.get("artistName", ""), artist, 0.7):
                    url, src = (it.get("artworkUrl100") or ""), "itunes-song"
                    break
        if not url:
            return None, ""
        url = url.replace("100x100bb", "600x600bb").replace("100x100", "600x600")
        try:
            data = self._get(url)
        except Exception:
            return None, ""
        if len(data) < 2048:
            return None, ""
        dest = self.dir / (hashlib.md5(url.encode()).hexdigest() + ".jpg")
        try:
            dest.write_bytes(data)
        except Exception:
            pass
        with self.lock:
            self.index[key] = {"cover": str(dest)}
            self.hits += 1
        return data, src

    def fetch_official_duration(self, artist: str, title: str) -> float:
        """查 iTunes trackTimeMillis；返回秒数，查不到返回 0.0（并缓存 0）。"""
        key = f"{norm_key(artist)}|{norm_key(title)}"
        if not key.strip("|"):
            return 0.0
        with self.lock:
            if key in self.track_meta:
                try:
                    return float(self.track_meta[key] or 0) / 1000.0
                except (TypeError, ValueError):
                    return 0.0
        ms = 0
        for it in self._search(f"{artist} {title}".strip(), "song"):
            if (self._near(it.get("trackName", ""), title)
                    and self._near(it.get("artistName", ""), artist, 0.7)):
                try:
                    ms = int(it.get("trackTimeMillis") or 0)
                except (TypeError, ValueError):
                    ms = 0
                if ms > 0:
                    break
        with self.lock:
            self.track_meta[key] = ms
        return ms / 1000.0

    def flush(self):
        try:
            self.map_path.write_text(json.dumps(self.index, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
        except Exception:
            pass
        try:
            self.meta_path.write_text(json.dumps(self.track_meta, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
        except Exception:
            pass


# ---------------------------------------------------------------- 数据模型

@dataclass
class Track:
    src: Path
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    track: int | None = None
    total: int | None = None
    disc: int | None = None
    year: str = ""
    genre: str = ""
    composer: str = ""
    lyrics: str = ""
    cover: bytes | None = None
    cover_src: str = ""
    duration: float = 0.0
    sr: int = 0
    ch: int = 0
    codec: str = ""
    br: int = 0
    rel_dir: str = ""
    dest: Path | None = None
    compilation: bool = False
    official_duration: float = 0.0
    action: str = ""
    status: str = ""
    note: str = ""

    @property
    def key(self):
        return norm_key(self.artist) + "|" + norm_key(self.title)


# ---------------------------------------------------------------- 主流程

def collect_inputs(paths):
    """展开输入为 (音频文件列表, ncm 列表)。"""
    audio, ncm = [], []
    for raw in paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            files = [x for x in p.rglob("*") if x.is_file()]
        elif p.is_file():
            files = [p]
        else:
            say(f"[!] 路径不存在，已跳过：{p}")
            continue
        for f in files:
            suf = f.suffix.lower()
            if suf == NCM_EXT:
                ncm.append(f)
            elif suf in SRC_AUDIO_EXTS:
                audio.append(f)
    return sorted(set(audio)), sorted(set(ncm))


def decode_ncm(files, ncmdump, work_dir: Path, log=say):
    """ncmdump 解出 mp3/flac；返回 (产出的音频文件列表, 原目录映射)。

    origin_map: {解出的音频 Path: [对应原 .ncm 所在父目录, ...]}
    """
    if not files:
        return [], {}
    if not ncmdump:
        log("[!] 未找到 ncmdump.exe，无法解码 .ncm。请指定 --ncmdump 或设置 IPOD_NCMDUMP")
        return [], {}
    work_dir.mkdir(parents=True, exist_ok=True)
    ncm_index = {}
    for f in sorted(set(files)):
        ncm_index.setdefault(norm_stem(f.name), []).append(f.parent)
    roots = sorted({str(f.parent) for f in files})
    # ncmdump 一次只能指定一个 -d，按来源目录分组调用，保持文件名对应关系
    total_before = set(work_dir.rglob("*"))
    for i, r in enumerate(roots, 1):
        log(f"解码 {i}/{len(roots)}：{r}")
        p = run([ncmdump, "-d", r, "-o", str(work_dir)], timeout=1800)
        if p.returncode != 0:
            log(f"  [!] ncmdump 返回 {p.returncode}：{(p.stderr or p.stdout or '').strip()[:200]}")
    got = [p for p in work_dir.rglob("*")
           if p.is_file() and p.suffix.lower() in SRC_AUDIO_EXTS]
    origin_map = {}
    for p in got:
        dirs = []
        for d in ncm_index.get(norm_stem(p.name), []):
            if d not in dirs:
                dirs.append(d)
        origin_map[p] = dirs
    log(f"解码完成：{len(got)} 个音频文件（其中新产出 "
        f"{len([p for p in got if p not in total_before])} 个）")
    return got, origin_map


def build_tracks(srcs, args, ffmpeg, ffprobe, fetcher, log=say,
                 origin_map=None, lrc_dirs=(), lrc_index=None):
    tracks = []
    origin_map = origin_map or {}
    for src in srcs:
        t = Track(src=src)
        extra_dirs = []
        for d in origin_map.get(src, []):
            if d not in extra_dirs:
                extra_dirs.append(d)
        for d in lrc_dirs or ():
            dd = Path(d).expanduser()
            if dd not in extra_dirs:
                extra_dirs.append(dd)
        meta = read_tags(src)
        pr = probe(src, ffprobe)
        t.duration = pr.get("duration", 0.0)
        t.codec, t.sr, t.ch, t.br = pr.get("codec", ""), pr.get("sr", 0), pr.get("ch", 0), pr.get("br", 0)

        # 文件名解析：先剥离 "01 - " 这类序号，再尝试 "艺人 - 曲名"
        # 必须在拆分前剥离，否则 "01 - Song" 会被误判成艺人 "01"
        stem = src.stem
        lead_no, rest = None, stem
        m0 = LEAD_NO_RE.match(stem)
        if m0:
            lead_no, rest = int(m0.group(1)), stem[m0.end():].strip() or stem
        m = NAME_SPLIT_RE.match(rest)
        name_artist = m.group("artist").strip() if m else ""
        name_title = m.group("title").strip() if m else rest

        t.title = meta["title"] or name_title
        t.artist = meta["artist"] or name_artist or "未知艺人"
        # 专辑名：标签优先；退化到目录名，但临时目录/根目录不能当专辑名
        pname = src.parent.name
        if pname.startswith("_") or pname.lower() in (
                "", ".", "待导入", "ipod输出", "inbox", "download", "downloads",
                "music", "音乐", "新建文件夹"):
            pname = ""
        t.album = meta["album"] or pname
        t.album_artist = meta["album_artist"] or t.artist
        t.track, t.total = meta["track"], meta["total"]
        # 明显失真的音轨号不可信（旧工具顺延编号会写成 166/323 这种）
        if t.track is not None and ((t.total and t.track > t.total)
                                    or (t.track > 99 and not t.total)):
            t.track = t.total = None
        if lead_no is not None and t.track is None:
            t.track = lead_no
        t.disc = meta["disc"]
        t.year, t.genre, t.composer = meta["year"], meta["genre"], meta["composer"]

        # 歌词：外部 .lrc 优先（可更新），否则沿用内嵌 USLT；无歌词时按占位规则写入纯音乐提示
        if not args.no_lyrics:
            placeholder = getattr(args, "lyrics_placeholder", LYRICS_PLACEHOLDER)
            lrc = find_lrc(src, extra_dirs=extra_dirs, lrc_index=lrc_index)
            if lrc:
                t.lyrics = lrc_to_plain(read_text(lrc))
            if not t.lyrics and meta["lyrics"]:
                t.lyrics = lrc_to_plain(meta["lyrics"])
            if not t.lyrics and placeholder:
                t.lyrics = placeholder

        # 封面：内嵌 → 本地图 → 联网
        if not args.no_cover:
            data, mime = read_embedded_cover(src)
            if data:
                t.cover, t.cover_src = normalize_cover(ffmpeg, data, args._imgtmp)[0], "内嵌"
            if not t.cover:
                lc = find_local_cover(src, t.album, extra_dirs=extra_dirs)
                if lc:
                    try:
                        t.cover = normalize_cover(ffmpeg, lc.read_bytes(), args._imgtmp)[0]
                        t.cover_src = f"本地:{lc.name}"
                    except Exception:
                        pass
            if not t.cover and args.online and fetcher:
                data, srcname = fetcher.fetch(t.artist, t.album, t.title)
                if data:
                    t.cover, t.cover_src = normalize_cover(ffmpeg, data, args._imgtmp)[0], srcname

        # 专辑名统一成简体（联网/繁体内嵌都可能带繁体）
        if args.simplify:
            t.title, t.artist = to_simplified(t.title), to_simplified(t.artist)
            t.album, t.album_artist = to_simplified(t.album), to_simplified(t.album_artist)
        if args.album:
            t.album = args.album
        if args.album_artist:
            t.album_artist = args.album_artist
        if not t.album:
            t.album = "未分类"

        # 试听片段检测：查 iTunes 官方时长（失败/查不到保持 0，直接放行）
        if (fetcher and args.online and not args.dry_run
                and not getattr(args, "no_preview_check", False)):
            try:
                t.official_duration = fetcher.fetch_official_duration(t.artist, t.title)
            except Exception:
                t.official_duration = 0.0

        tracks.append(t)
    return tracks


def assign_numbers(tracks, start_track: int, renumber: bool = False):
    """按 (专辑, 碟) 分组，给缺音轨号的按文件名顺序补号；--renumber 则整组重排。"""
    groups = {}
    for t in tracks:
        groups.setdefault((norm_key(t.album), t.disc or 1), []).append(t)
    for _, items in groups.items():
        items.sort(key=lambda x: (x.track if x.track is not None else 10**6, x.src.name.lower()))
        if renumber:
            for i, t in enumerate(items):
                t.track, t.total = start_track + i, len(items)
        else:
            used = {x.track for x in items if x.track is not None}
            nxt = start_track
            for t in items:
                if t.track is None:
                    while nxt in used:
                        nxt += 1
                    t.track = nxt
                    used.add(nxt)
                    nxt += 1
        mx = max((x.track for x in items if x.track), default=0)
        nums = [x.track for x in items if x.track]
        # 只有「编号连续覆盖整张专辑」才补总曲数，局部专辑不臆造 N/M
        if (len(items) >= 2 and len(set(nums)) == len(nums)
                and all(1 <= n <= len(items) for n in nums)):
            for x in items:
                if not x.total:
                    x.total = len(items)
        else:
            for x in items:
                if x.total and x.track and x.total < mx:
                    x.total = None


def plan_outputs(tracks, out_root: Path, flat: bool, overwrite: bool,
                 prefix_custom="", log=say, name_style="track-title"):
    used = set()
    for t in tracks:
        folder = out_root if flat else out_root / safe_name(t.album, 60)
        if name_style == "artist-title":
            base = f"{safe_name(t.artist, 45)} - {safe_name(t.title, 70)}"
        else:
            base = f"{t.track:02d} - {safe_name(t.title, 70)}" if t.track else safe_name(t.title, 70)
        if prefix_custom:
            base = f"{prefix_custom}{base}"
        cand = folder / f"{base}.mp3"
        i = 2
        while str(cand).lower() in used:
            cand = folder / f"{base} ({i}).mp3"
            i += 1
        used.add(str(cand).lower())
        t.dest = cand
        if cand.exists() and not overwrite:
            t.status = "跳过"
            t.note = "输出已存在（--overwrite 可覆盖）"


def transcode(t: Track, args, ffmpeg):
    """合规 mp3 直接复用（不二次有损）；其余用 libmp3lame 重编码。"""
    t.dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = t.dest.with_name(t.dest.stem + ".part.mp3")
    can_copy = (t.codec == "mp3" and not args.force_transcode
                and 0 < t.br <= MAX_BITRATE and t.sr in TARGET_SR
                and 0 < t.ch <= 2 and t.duration > 0)
    if can_copy:
        shutil.copy2(t.src, tmp)
        t.action = "复用"
        return tmp
    if not ffmpeg:
        raise RuntimeError("未找到 ffmpeg，无法转码")
    sr = t.sr if t.sr in TARGET_SR else 44100
    ch = 2 if t.ch > 2 else (t.ch or 2)
    p = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
             "-i", str(t.src), "-map", "0:a:0", "-map_metadata", "-1",
             "-vn", "-sn", "-dn", "-c:a", "libmp3lame", "-b:a", args.bitrate,
             "-ar", str(sr), "-ac", str(ch), "-write_xing", "1",
             "-id3v2_version", "3", "-f", "mp3", str(tmp)], timeout=900)
    if p.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 8192:
        raise RuntimeError((p.stderr or "").strip()[:200] or "ffmpeg 转码失败")
    t.action = f"转码{args.bitrate}"
    return tmp


def write_tags(path: Path, t: Track):
    audio = MP3(str(path))
    if audio.tags is None:
        audio.add_tags()
    tag = audio.tags
    # 逐个删帧（ID3.delete() 需要绑定文件对象，这里是内存态标签，不适用）
    for k in list(tag.keys()):
        del tag[k]

    tag.add(TIT2(encoding=1, text=t.title or t.src.stem))
    tag.add(TPE1(encoding=1, text=t.artist or "未知艺人"))
    tag.add(TPE2(encoding=1, text=t.album_artist or t.artist or "未知艺人"))
    tag.add(TALB(encoding=1, text=t.album or "未分类"))
    if t.track:
        tag.add(TRCK(encoding=1, text=f"{t.track}/{t.total}" if t.total else str(t.track)))
    if t.disc:
        tag.add(TPOS(encoding=1, text=str(t.disc)))
    if t.year and len(t.year) == 4:
        tag.add(TDRC(encoding=1, text=t.year))
    if t.genre:
        g = re.sub(r"^\(?\d+\)?", "", t.genre).strip()
        if g and g.lower() not in ("unknown", "未知"):
            tag.add(TCON(encoding=1, text=g))
    if t.composer:
        tag.add(TCOM(encoding=1, text=t.composer))
    if t.compilation:
        tag.add(TCMP(encoding=1, text="1"))
    if t.cover:
        mime = "image/png" if t.cover[:4] == b"\x89PNG" else "image/jpeg"
        tag.add(APIC(encoding=0, mime=mime, type=3, desc="", data=t.cover))
    if t.lyrics:
        lang = "chi" if CJK_RE.search(t.lyrics) else "eng"
        tag.add(USLT(encoding=1, lang=lang, desc="", text=t.lyrics))
    # v2_version=3：iPod 对 2.4 + UTF-8 的中文支持不稳；v1=0：不留重复的老式 ID3v1
    tag.save(str(path), v1=0, v2_version=3)


def verify(path: Path, t: Track):
    issues = []
    try:
        audio = MP3(str(path))
        tag = audio.tags
        if tag is None:
            return ["无 ID3 标签"]
        v = tag.version
        if tuple(v[:2]) != (2, 3):
            issues.append(f"ID3 版本 {v[0]}.{v[1]}（应为 2.3）")
        for fid, label in (("TIT2", "标题"), ("TPE1", "艺人"), ("TALB", "专辑")):
            if not str(tag.get(fid, "") or "").strip():
                issues.append(f"缺{label}")
        apic = tag.getall("APIC")
        if apic:
            a = apic[0]
            if int(a.type) != 3:
                issues.append("封面帧不是 front cover")
            data = a.data or b""
            if len(data) > COVER_MAX_BYTES:
                issues.append("封面体积超400KB")
            w, h = read_img_side(data)
            if w and h and max(w, h) > COVER_MAX_SIDE:
                issues.append("封面尺寸超600px")
        if t.cover and not apic:
            issues.append("封面未写入")
        if t.lyrics and not tag.getall("USLT"):
            issues.append("歌词未写入")

        # 歌词质量
        us = tag.getall("USLT")
        if us:
            u = us[0]
            txt = str(u.text or "")
            if not txt.strip():
                issues.append("歌词为空")
            if POLLUTED in txt:
                issues.append("歌词残留JSON")
            if TS_RE.search(txt) or QRC_RE.search(txt) or re.search(r"<\d{1,3}:\d{1,2}", txt):
                issues.append("歌词残留时间轴")
            if getattr(u, "encoding", 1) != 1:
                issues.append("歌词编码非UTF-16")

        info = audio.info
        dur = float(getattr(info, "length", 0) or 0)
        br = int(getattr(info, "bitrate", 0) or 0)
        sr = int(getattr(info, "sample_rate", 0) or 0)
        ch = int(getattr(info, "channels", 0) or 0)
        if t.duration and abs(dur - t.duration) > max(DUR_TOL, t.duration * 0.02):
            issues.append(f"时长 {dur:.1f}s ≠ 源 {t.duration:.1f}s")
        if br and br < 96000:
            issues.append(f"码率偏低 {br // 1000}kbps")
        if br > MAX_BITRATE:
            issues.append("码率超限")
        if sr and sr not in TARGET_SR:
            issues.append("采样率不合规")
        if ch > 2:
            issues.append("声道数超限")

        # 试听片段检测
        if t.official_duration and t.official_duration > 0:
            if dur < t.official_duration - max(12.0, t.official_duration * 0.12):
                issues.append(
                    f"疑似试听片段（实测 {dur:.1f}s / 官方 {t.official_duration:.1f}s）")
    except Exception as e:
        issues.append(f"读取失败：{e}")
    return issues


def work(t: Track, args, ffmpeg):
    if t.status == "跳过":
        return t
    tmp = None
    try:
        tmp = transcode(t, args, ffmpeg)
        write_tags(tmp, t)
        issues = verify(tmp, t)
        if issues:
            t.status, t.note = "需处理", "；".join(issues)
            bad_dir = args.out / "_需处理"
            bad_dir.mkdir(parents=True, exist_ok=True)
            t.dest = bad_dir / t.dest.name
            t.dest.parent.mkdir(parents=True, exist_ok=True)
        else:
            t.status = "完成"
        if t.dest.exists() and t.dest != tmp:
            t.dest.unlink()
        os.replace(tmp, t.dest)
        tmp = None
    except Exception as e:
        # 禁止删除 t.dest：--overwrite 模式下转码/写标签失败不能误删原有成品
        t.status, t.note = "失败", str(e)[:160]
    finally:
        if tmp and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return t


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def write_report(path: Path, tracks):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["状态", "处理方式", "标题", "艺人", "专辑", "音轨", "时长(秒)",
                    "封面", "歌词", "输出路径", "源文件", "备注"])
        for t in tracks:
            try:
                dur = f"{MP3(str(t.dest)).info.length:.1f}" if t.dest and t.dest.is_file() else ""
            except Exception:
                dur = ""
            try:
                rel = str(t.dest.relative_to(path.parent)) if t.dest else ""
            except ValueError:
                rel = str(t.dest) if t.dest else ""
            w.writerow([t.status, t.action, t.title, t.artist, t.album,
                        f"{t.track}/{t.total}" if t.total else (t.track or ""),
                        dur, "有" if t.cover else "无", "有" if t.lyrics else "无",
                        rel, t.src.name, t.note])


def _verify_one(p: Path, ffprobe: str):
    t = Track(src=p)
    meta = read_tags(p)
    t.title, t.artist, t.album = meta["title"], meta["artist"], meta["album"]
    t.track, t.total, t.lyrics = meta["track"], meta["total"], meta["lyrics"]
    info = None
    try:
        info = MP3(str(p)).info
    except Exception:
        info = None
    if info is not None and float(getattr(info, "length", 0) or 0) > 0:
        t.duration = float(info.length or 0)
        t.br = int(getattr(info, "bitrate", 0) or 0)
        t.sr = int(getattr(info, "sample_rate", 0) or 0)
        t.ch = int(getattr(info, "channels", 0) or 0)
        t.codec = "mp3"
    else:
        pr = probe(p, ffprobe)
        t.duration = pr.get("duration", 0)
        t.br, t.sr, t.ch = pr.get("br", 0), pr.get("sr", 0), pr.get("ch", 0)
        t.codec = pr.get("codec", "")
    data, _ = read_embedded_cover(p)
    t.cover = data
    issues = verify(p, t)
    row = [p.name, t.title, t.artist, t.album, t.track or "",
           f"{t.duration:.1f}", f"{t.br // 1000}k", f"{t.sr}",
           "有" if t.cover else "无", "有" if t.lyrics else "无",
           "；".join(issues) or "正常"]
    return p, row, issues


def verify_only(root: Path, ffprobe: str, report: Path | None):
    files = sorted(p for p in root.rglob("*.mp3") if p.is_file())
    say(f"校验目录：{root}")
    say(f"mp3 文件：{len(files)}")
    rows, bad = [], 0
    results = []
    if files:
        workers = min(8, max(2, os.cpu_count() or 2))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            results = list(ex.map(lambda p: _verify_one(p, ffprobe), files))
    for p, row, issues in results:
        if issues:
            bad += 1
            say(f"[需处理] {p.relative_to(root)} — {'；'.join(issues)}")
        rows.append(row)
    say(f"\n合规 {len(files) - bad} / {len(files)}，需处理 {bad}")
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        with open(report, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["文件名", "标题", "艺人", "专辑", "音轨", "时长", "码率",
                        "采样率", "封面", "歌词", "问题"])
            w.writerows(rows)
        say(f"报告：{report}")
    return 0 if bad == 0 else 3


def fix_cover(root: Path, ffmpeg: str, img_tmp: Path, dry=False):
    """原位修封面帧：把 type≠3 或过大的 APIC 改成 front cover，不动音频数据。"""
    files = sorted(p for p in root.rglob("*.mp3") if p.is_file())
    fixed = already = nop = failed = md5_ok = 0
    say(f"封面体检：{root}（{len(files)} 个 mp3）")
    for p in files:
        try:
            tag = ID3(str(p))
        except Exception:
            nop += 1
            continue
        ap = tag.getall("APIC")
        if not ap:
            nop += 1
            continue
        data, mime = normalize_cover(ffmpeg, ap[0].data, img_tmp)
        ok_type = int(ap[0].type) == 3
        if ok_type and len(ap) == 1 and mime == ap[0].mime and data == ap[0].data:
            already += 1
            continue
        if dry:
            fixed += 1
            continue
        try:
            before = audio_md5(p)
            tag.delall("APIC")
            tag.add(APIC(encoding=0, mime=mime or "image/jpeg", type=3, desc="",
                         data=data or ap[0].data))
            tag.save(str(p), v1=0, v2_version=3)
            after = audio_md5(p)
            if before != after:
                failed += 1
                say(f"[MD5异常] {p.name}：音频区字节前后不一致")
                continue
            md5_ok += 1
            fixed += 1
        except Exception as e:
            failed += 1
            say(f"[失败] {p.name}：{e}")
    summary = (f"修好 {fixed}｜本来就合规 {already}｜无封面跳过 {nop}｜失败 {failed}"
               + (f"｜音频MD5校验通过 {md5_ok}/{fixed}" if not dry else "")
               + ("（空跑，未写入）" if dry else ""))
    say(summary)
    return 0 if not failed else 3


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    ap = argparse.ArgumentParser(
        prog="ipod_nano_prep",
        description="把网易云 .ncm / mp3+lrc 转成 iPod nano 5 可正确显示标签、封面、歌词的 mp3",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""示例：
  # 整个收件箱（含 .ncm 与 mp3+lrc）→ 输出目录
  python ipod_nano_prep.py "D:/Music/Inbox" -o "D:/Music/iPod"

  # 单张专辑，手动指定专辑名与起始音轨
  python ipod_nano_prep.py "D:/Music/Battle Studies" -o "D:/Music/iPod" \\
         --album "Battle Studies" --album-artist "John Mayer" --track-start 1

  # 只体检已有库，不改文件
  python ipod_nano_prep.py --verify-only "D:/Music/iPod"
""")
    ap.add_argument("inputs", nargs="*", help="输入目录或文件（.ncm / .mp3 / .flac / .m4a / .wav）")
    ap.add_argument("-o", "--out", help="输出根目录（默认：输入目录下的 iPod输出）")
    ap.add_argument("--album", default="", help="强制指定专辑名（整批同一专辑时用）")
    ap.add_argument("--album-artist", default="", help="强制指定专辑艺人")
    ap.add_argument("--compilation", action="store_true",
                    help="按合辑处理：专辑艺人写 Various Artists 并置 TCMP=1")
    ap.add_argument("--track-start", type=int, default=1, help="缺音轨号时的起始序号（默认 1）")
    ap.add_argument("--renumber", action="store_true",
                    help="整批按文件名顺序强制重排音轨号（配合 --album 整理现场录音/合辑）")
    ap.add_argument("--bitrate", default="256k", help="重编码码率（默认 256k，可选 320k/192k）")
    ap.add_argument("--jobs", type=int, default=0, help="并发数（默认 CPU 核数一半，最多 6）")
    ap.add_argument("--no-online", dest="online", action="store_false", help="不联网补封面")
    ap.add_argument("--no-preview-check", action="store_true",
                    help="关闭 iTunes 官方时长试听片段检测")
    ap.add_argument("--no-lyrics", action="store_true", help="不写歌词")
    ap.add_argument("--lyrics-placeholder", default=LYRICS_PLACEHOLDER,
                    help="无歌词/纯音乐（缺 .lrc 或清洗后无正文）时的占位歌词（传空串可关闭）")
    ap.add_argument("--lrc-dir", action="append", default=[],
                    help="额外歌词根目录（可重复指定，如 D:\\Music\\CloudMusic\\MP3）")
    ap.add_argument("--name-style", choices=("track-title", "artist-title"),
                    default="track-title",
                    help="输出命名风格：track-title（NN - 曲名）或 artist-title（艺人 - 曲名）")
    ap.add_argument("--no-cover", action="store_true", help="不写封面")
    ap.add_argument("--no-simplify", dest="simplify", action="store_false", help="不做繁转简")
    ap.add_argument("--force-transcode", action="store_true", help="即使源 mp3 已合规也重编码")
    ap.add_argument("--overwrite", action="store_true", help="覆盖已存在的输出文件")
    ap.add_argument("--flat", action="store_true", help="不建专辑子目录，全部平铺")
    ap.add_argument("--dry-run", action="store_true", help="只列计划，不写文件、不联网")
    ap.add_argument("--verify-only", metavar="目录", help="只校验已有 mp3，不做任何修改")
    ap.add_argument("--fix-cover", metavar="目录",
                    help="原位修已有 mp3 的封面帧（type→front cover、压缩到 600px），不动音频")
    ap.add_argument("--report", help="CSV 报告路径（默认输出目录下 _处理报告_时间.csv）")
    ap.add_argument("--ncmdump", default="", help="ncmdump.exe 路径")
    ap.add_argument("--ffmpeg", default="", help="ffmpeg.exe 路径")
    ap.add_argument("--keep-work", action="store_true", help="保留 _解码中 临时目录")
    args = ap.parse_args(argv)

    args.online = getattr(args, "online", True)
    args.simplify = getattr(args, "simplify", True)

    ffmpeg, ffprobe = find_ffmpeg(args.ffmpeg)
    ncmdump = find_ncmdump(args.ncmdump)

    if args.verify_only:
        return verify_only(Path(args.verify_only).expanduser(), ffprobe,
                           Path(args.report) if args.report else None)

    if args.fix_cover:
        args._imgtmp = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ipod_nano_prep" / "imgtmp"
        if not ffmpeg:
            say("[!] 修封面需要 ffmpeg（缩放/转码图片）。")
            return 2
        return fix_cover(Path(args.fix_cover).expanduser(), ffmpeg, args._imgtmp,
                         dry=args.dry_run)

    if not args.inputs:
        ap.print_help()
        return 2
    if not ffmpeg:
        say("[!] 未找到 ffmpeg。请安装后重试，或用 --ffmpeg 指定路径。")
        return 2

    audio, ncm = collect_inputs(args.inputs)
    say(f"{APP} v{VER}")
    say(f"ffmpeg：{ffmpeg}")
    say(f"ncmdump：{ncmdump or '（未找到，仅处理已有音频）'}")
    say(f"输入：音频 {len(audio)} 个，.ncm {len(ncm)} 个")

    first = Path(args.inputs[0]).expanduser()
    out_root = Path(args.out).expanduser() if args.out else (
        first if first.is_dir() else first.parent) / "iPod输出"
    if not args.dry_run:
        out_root.mkdir(parents=True, exist_ok=True)
    args.out = out_root
    work_dir = out_root / "_解码中"
    args._imgtmp = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ipod_nano_prep" / "imgtmp"
    args._imgtmp.mkdir(parents=True, exist_ok=True)

    decoded, origin_map = [], {}
    if ncm and not args.dry_run:
        decoded, origin_map = decode_ncm(ncm, ncmdump, work_dir)
    elif ncm and args.dry_run:
        say("空跑：跳过解码")
    srcs = audio + decoded
    if ncm and args.dry_run:
        say(f"另有 {len(ncm)} 个 .ncm 将在正式运行时先解码，空跑不展开")
    if not srcs:
        say("没有可处理的音频文件。")
        return 1
    say(f"待处理音频：{len(srcs)} 个\n")

    fetcher = None
    if args.online and not args.dry_run:
        fetcher = CoverFetcher(Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ipod_nano_prep" / "covers")
    elif args.online and args.dry_run:
        say("空跑：不联网补封面")

    lrc_index = build_lrc_index(args.lrc_dir) if args.lrc_dir else None
    tracks = build_tracks(srcs, args, ffmpeg, ffprobe, fetcher,
                          origin_map=origin_map, lrc_dirs=args.lrc_dir,
                          lrc_index=lrc_index)
    if args.compilation:
        for t in tracks:
            t.album_artist, t.compilation = "Various Artists", True
    assign_numbers(tracks, args.track_start, args.renumber)
    plan_outputs(tracks, out_root, args.flat, args.overwrite,
                 name_style=args.name_style)

    if args.dry_run:
        say(f"{'状态':<6}{'音轨':<6}{'标题':<40}输出")
        for t in tracks:
            say(f"{'跳过' if t.status == '跳过' else '计划':<6}"
                f"{(t.track or ''):<6}{t.title[:38]:<40}{t.dest}")
        say(f"\n共 {len(tracks)} 首，未写入任何文件。")
        return 0

    jobs = args.jobs or min(6, max(1, (os.cpu_count() or 2) // 2))
    say(f"开始处理（{jobs} 并发）…")
    done = 0
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        futs = {ex.submit(work, t, args, ffmpeg): t for t in tracks}
        for fu in as_completed(futs):
            t = fu.result()
            done += 1
            if t.status != "完成":
                say(f"[{t.status}] {t.artist} - {t.title}：{t.note}")
            elif done % 20 == 0:
                say(f"  进度 {done}/{len(tracks)}")

    # 统计
    ok = [t for t in tracks if t.status == "完成"]
    total_bytes = sum(t.dest.stat().st_size for t in ok if t.dest and t.dest.is_file())
    n_cover = sum(1 for t in ok if t.cover)
    n_lyr = sum(1 for t in ok if t.lyrics)
    albums = {}
    for t in ok:
        albums[t.album] = albums.get(t.album, 0) + 1

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    report = Path(args.report) if args.report else out_root / f"_处理报告_{stamp}.csv"
    write_report(report, tracks)

    say("")
    say("=" * 58)
    say(f"完成 {len(ok)} 首｜跳过 {sum(1 for t in tracks if t.status == '跳过')}"
        f"｜需处理 {sum(1 for t in tracks if t.status == '需处理')}"
        f"｜失败 {sum(1 for t in tracks if t.status == '失败')}")
    say(f"封面 {n_cover}/{len(ok)}｜歌词 {n_lyr}/{len(ok)}")
    say(f"输出体积 {human(total_bytes)}（{len(albums)} 张专辑）")
    for name, n in sorted(albums.items(), key=lambda x: -x[1])[:10]:
        say(f"  {n:>3} 首  {name}")
    if len(albums) > 10:
        say(f"  …… 其余 {len(albums) - 10} 张专辑")
    say(f"输出目录 {out_root}")
    say(f"报告     {report}")
    if fetcher:
        say(f"联网：请求 {fetcher.requests} 次，命中 {fetcher.hits} 次")
    say("=" * 58)

    if not args.keep_work and work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)

    if any(t.status in ("需处理", "失败") for t in tracks):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
