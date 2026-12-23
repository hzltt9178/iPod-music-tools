#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""轻量零依赖排除曲目规则加载与双侧归一化匹配模块。"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

PUNCT_RE = re.compile(r"[\s_\-·・.,，。、:：;；!！?？'\"“”‘’()（）\[\]【】/\\|~`@#$%^&*+=<>《》]+")


@dataclass(frozen=True)
class ExclusionRule:
    """单条排除规则：raw 保存原始行用于提示，parts 保存归一化后的 1 或 2 个片段。"""
    raw: str
    parts: tuple[str, ...]


def normalize_match_text(text: str) -> str:
    """NFKC + 小写 + 去标点空白，与 netease_order.norm_keep_brackets 口径一致。"""
    return PUNCT_RE.sub("", unicodedata.normalize("NFKC", text or "").lower())


def load_exclusions(file_path: Path | None) -> list[ExclusionRule]:
    """从文本文件加载排除规则（utf-8-sig，忽略空行与 # 注释）。

    file_path 为 None 时返回空列表；若显式传入了不存在的路径则抛 FileNotFoundError。
    """
    if file_path is None:
        return []
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"排除清单文件不存在：{path}")

    rules: list[ExclusionRule] = []
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        # 优先按「 — 」/「 -- 」/「 - 」拆成「歌名 + 艺人」两段，避免把连字符歌名误拆
        if re.search(r"\s+(?:—|--|-)\s+", line):
            chunks = re.split(r"\s+(?:—|--|-)\s+", line, maxsplit=1)
        elif "—" in line:
            chunks = line.split("—", 1)
        else:
            chunks = [line]
        parts = tuple(p for c in chunks if (p := normalize_match_text(c)))
        if parts:
            rules.append(ExclusionRule(raw=line, parts=parts))
    return rules


def matches_exclusion(rules: list[ExclusionRule], *fields: str) -> str | None:
    """检查任意字段组合是否命中排除规则，命中返回原始规则文本，否则返回 None。"""
    if not rules:
        return None
    norm_fields = [nf for f in fields if (nf := normalize_match_text(f))]
    if not norm_fields:
        return None
    for rule in rules:
        if len(rule.parts) == 1:
            needle = rule.parts[0]
            if any(needle in nf for nf in norm_fields):
                return rule.raw
        else:
            # 双段规则支持「歌名/艺人」独立字段或同一文本（如文件名/EXTINF），兼顾顺序反转
            if all(any(part in nf for nf in norm_fields) for part in rule.parts):
                return rule.raw
    return None
