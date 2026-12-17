#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""轻量零依赖 .env 加载器（仅使用标准库）。

从仓库根目录的 `.env` 读取 KEY=VALUE 写入 `os.environ`（不覆盖已存在的环境变量）。
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_LOADED = False


def load_env(env_file: Path | None = None) -> None:
    """加载 .env 文件到 os.environ（幂等，已存在的环境变量优先）。"""
    global _LOADED
    if _LOADED and env_file is None:
        return
    path = env_file or (REPO_ROOT / ".env")
    if env_file is None:
        _LOADED = True
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            os.environ.setdefault(key, val)


def env_path(key: str, default: str) -> Path:
    """读取单个路径型环境变量，未设置时返回默认值。"""
    load_env()
    val = os.environ.get(key, "").strip()
    return Path(val) if val else Path(default)


def env_paths(key: str, defaults: list[str]) -> list[Path]:
    """读取多路径环境变量（Windows 用 `;` 或系统 `os.pathsep` 分隔）。"""
    load_env()
    raw = os.environ.get(key, "").strip()
    if not raw:
        return [Path(d) for d in defaults]
    sep = ";" if ";" in raw else os.pathsep
    items = [p.strip() for p in raw.split(sep) if p.strip()]
    return [Path(p) for p in items] if items else [Path(d) for d in defaults]
