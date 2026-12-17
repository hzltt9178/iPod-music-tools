#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
embed_lyrics.py — 跨目录把 CloudMusic 的 .lrc 写入 待导入 里 mp3 的 ID3 USLT 帧。

背景与设计要点：
1. lrc2uslt.py 要求 lrc 与 mp3 同目录同名，实际 lrc 都在 CloudMusic 下、
   mp3 已转换到 待导入 并按专辑分目录。故复用其 read_text（编码识别），
   改用「文件名归一化」匹配（忽略扩展名与 Windows 的 " (1)" 重名后缀）。
2. 网易云的 .lrc 多为「混合格式」：正文是标准 [mm:ss.xx] 行，
   但作词/作曲等元信息行是逐字歌词的 JSON 对象 {"t":0,"c":[{"tx":"作词: "}]}。
  直接按时间轴正则清洗会把整行 JSON 当歌词塞进标签，故需先解析 JSON 取 tx。
3. 元信息行（作词/作曲/编曲…）不属于歌词正文，需过滤。
4. 若清洗后无正文（纯音乐、或 lrc 只有元信息），默认不写入；
   若此前已写入被污染的内容，则删除该 USLT。
5. 写入 ID3v2.3 + UTF-16：iPod 对 v2.4 + UTF-8 的中文支持不稳定。

用法：
    python embed_lyrics.py --dry-run
    python embed_lyrics.py
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _env import env_path, env_paths  # noqa: E402
from lrc2uslt import read_text  # noqa: E402

from mutagen.id3 import ID3, ID3NoHeaderError, USLT  # noqa: E402
from mutagen.mp3 import MP3  # noqa: E402

MP3_ROOT = env_path("IPOD_STAGING_DIR", "./staging")
LRC_ROOTS = env_paths("IPOD_LRC_DIRS", ["./lyrics"])

DUP_RE = re.compile(r"\s*\(\d+\)$")
TS_RE = re.compile(r"\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]")
QRC_RE = re.compile(r"^\[\d+,\d+\]")
POLLUTED = '{"t":'  # 被上一版脚本写坏的标志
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
PLACEHOLDER = "纯音乐，请欣赏"
# 少数元信息行没写冒号（如「混音 奇哥」「录音室112F Recording Studio」）。
# 仅对这类几乎不会出现在歌词正文中的强标识词做行首匹配，并限制行长。
STRONG_META = ("录音室", "录音棚", "混音", "母带", "制作人", "编曲", "作词", "作曲",
               "出品", "发行", "企划", "统筹", "监制")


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


def norm_text(s: str) -> str:
    return DUP_RE.sub("", s or "").strip().lower()


def norm(name: str) -> str:
    """去扩展名 + 去 (1) 后缀 + 小写，作为跨目录匹配键。"""
    return norm_text(Path(name).stem)


def audio_md5(path: Path) -> str:
    """跳过 ID3v2 头（含可选 footer）与尾部 ID3v1 后，对音频字节流算 MD5。"""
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


def to_lyrics(lrc: str) -> str:
    """把混合格式 lrc 清洗为纯歌词文本。"""
    out = []
    for raw in lrc.splitlines():
        line = raw.strip()
        if not line:
            continue

        # 1) 逐字歌词的 JSON 元信息行
        if line.startswith("{") and '"c"' in line:
            try:
                obj = json.loads(line)
                segs = obj.get("c") or []
                line = "".join(
                    s.get("tx", "") for s in segs if isinstance(s, dict)
                ).strip()
            except (ValueError, TypeError):
                continue  # 解析不了就丢弃，避免把 JSON 塞进标签
            if not line:
                continue

        # 2) QRC 逐字行 [起始,时长]文本(字起,字长)
        if QRC_RE.match(line):
            line = QRC_RE.sub("", line)
            line = re.sub(r"\(\d+,\d+\)", "", line).strip()

        # 3) 标准时间轴（含一行多时间戳）
        line = TS_RE.sub("", line).strip()
        if not line:
            continue

        # 4) 过滤作词/作曲等元信息
        if is_meta(line):
            continue

        out.append(line)

    # 去掉连续重复行（部分源每行重复两次）
    dedup = []
    for l in out:
        if not dedup or dedup[-1] != l:
            dedup.append(l)
    return "\n".join(dedup)


def build_lrc_index(roots=None):
    roots = LRC_ROOTS if roots is None else roots
    idx, conflicts = {}, []
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for p in root.rglob("*"):
            if p.is_file() and p.suffix.lower() == ".lrc":
                k = norm(p.name)
                if k in idx and idx[k] != p:
                    conflicts.append((k, idx[k], p))
                idx.setdefault(k, p)
    return idx, conflicts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="跨目录把 .lrc 写入 mp3 的 USLT 帧")
    ap.add_argument("--music", default=str(MP3_ROOT), help="mp3 根目录")
    ap.add_argument("--lrc-dir", action="append", default=None,
                    help="歌词根目录（可重复指定；未传时用默认两个 CloudMusic 目录）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--write-placeholder", action="store_true",
                    help=".lrc 清洗后无正文时写入占位“纯音乐，请欣赏”")
    ap.add_argument("--no-verify-md5", action="store_true",
                    help="实际写入时跳过音频区 MD5 校验")
    args = ap.parse_args(argv)

    music_root = Path(args.music)
    lrc_roots = ([Path(x) for x in args.lrc_dir] if args.lrc_dir else LRC_ROOTS)
    verify_md5 = not args.no_verify_md5

    lrc_idx, conflicts = build_lrc_index(lrc_roots)
    mp3s = sorted(p for p in music_root.rglob("*")
                  if p.is_file() and p.suffix.lower() == ".mp3")
    print(f"lrc 索引 {len(lrc_idx)} 条；mp3 {len(mp3s)} 首；键冲突 {len(conflicts)} 处")

    st = dict(written=0, fixed=0, kept=0, no_lrc=0, no_text=0, cleaned=0, failed=0, placeholder=0)
    no_lrc, no_text, fails, previews = [], [], [], []

    for p in mp3s:
        try:
            if MP3(str(p)).info.length < 60:
                previews.append(p)
        except Exception:
            pass

        lrc = lrc_idx.get(norm(p.name))
        if lrc is None:
            # 回退：从 ID3 读 TPE1 + TIT2，尝试 "艺人 - 曲名" / "曲名"
            try:
                tg = ID3(str(p))
                art = str(tg.get("TPE1", "") or "").strip()
                ttl = str(tg.get("TIT2", "") or "").strip()
            except Exception:
                art = ttl = ""
            keys = []
            if art and ttl:
                keys.append(norm_text(f"{art} - {ttl}"))
            if ttl:
                keys.append(norm_text(ttl))
            for k in keys:
                if k and k in lrc_idx:
                    lrc = lrc_idx[k]
                    break
        if lrc is None:
            st["no_lrc"] += 1
            no_lrc.append(p)
            continue

        lyrics = to_lyrics(read_text(lrc))

        try:
            try:
                tag = ID3(str(p))
            except ID3NoHeaderError:
                tag = ID3()
            olds = tag.getall("USLT")
            old_txt = "\n".join(str(f.text) for f in olds).strip()
            old_dirty = POLLUTED in old_txt

            if not lyrics and not args.write_placeholder:
                # 无正文歌词（纯音乐/仅有元信息）：清掉此前写坏的标签
                st["no_text"] += 1
                no_text.append(p)
                if old_dirty:
                    st["cleaned"] += 1
                    if not args.dry_run:
                        before = audio_md5(p) if verify_md5 else ""
                        tag.delall("USLT")
                        tag.save(str(p), v2_version=3)
                        if verify_md5 and audio_md5(p) != before:
                            st["failed"] += 1
                            fails.append((p, "音频区MD5不一致"))
                continue

            if not lyrics and args.write_placeholder:
                lyrics = PLACEHOLDER

            if lyrics == PLACEHOLDER:
                st["placeholder"] += 1

            if olds and not old_dirty and old_txt == lyrics:
                st["kept"] += 1
                continue

            mode = "fixed" if ((olds and not old_dirty and old_txt != lyrics) or old_dirty) else "written"
            if args.dry_run:
                st[mode] += 1
                continue

            before = audio_md5(p) if verify_md5 else ""
            tag.delall("USLT")
            tag.add(USLT(encoding=1, lang="chi", desc="", text=lyrics))
            tag.save(str(p), v2_version=3)
            if verify_md5 and audio_md5(p) != before:
                st["failed"] += 1
                fails.append((p, "音频区MD5不一致"))
                continue
            st[mode] += 1
        except Exception as e:
            st["failed"] += 1
            fails.append((p, str(e)))

    mode = "空跑统计（未写入）" if args.dry_run else "实际写入"
    print(f"\n模式：{mode}")
    print(f"  新增写入      : {st['written']}")
    print(f"  修复/覆盖     : {st['fixed']}")
    print(f"  已一致·保留   : {st['kept']}")
    print(f"  无正文歌词    : {st['no_text']}" + (f"（清理脏标签 {st['cleaned']}）" if st["cleaned"] else ""))
    print(f"  其中纯音乐占位: {st['placeholder']}")
    print(f"  缺 lrc        : {st['no_lrc']}")
    print(f"  写入失败      : {st['failed']}")

    for lst, label in ((no_lrc, "缺 lrc"), (no_text, "无正文歌词")):
        if lst:
            print(f"\n[{label}] {len(lst)} 首：")
            for p in lst:
                try:
                    print(f"  {p.relative_to(music_root)}")
                except ValueError:
                    print(f"  {p}")
    if fails:
        print(f"\n[写入失败] {len(fails)} 首：")
        for p, e in fails:
            print(f"  {p.name}: {e}")
    if previews:
        print(f"\n时长 <60s（疑似试听片段）：{len(previews)} 首")
        for p in previews:
            print(f"  {p.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
