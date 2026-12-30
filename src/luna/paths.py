"""配置目录与缓存目录的位置。"""

from __future__ import annotations

import os
from pathlib import Path


def _xdg_dir(env_name: str, fallback: Path) -> Path:
    value = os.environ.get(env_name)
    if value:
        return Path(value).expanduser()
    return fallback


def config_dir() -> Path:
    """返回配置目录，支持 LUNA_CONFIG_DIR 覆盖。"""
    override = os.environ.get("LUNA_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    return _xdg_dir("XDG_CONFIG_HOME", Path.home() / ".config") / "luna"


def cache_dir() -> Path:
    """返回缓存目录，支持 LUNA_CACHE_DIR 覆盖。"""
    override = os.environ.get("LUNA_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    return _xdg_dir("XDG_CACHE_HOME", Path.home() / ".cache") / "luna"


def state_dir() -> Path:
    """返回状态目录（操作历史等），支持 LUNA_STATE_DIR 覆盖。"""
    override = os.environ.get("LUNA_STATE_DIR")
    if override:
        return Path(override).expanduser()
    return _xdg_dir("XDG_STATE_HOME", Path.home() / ".local" / "state") / "luna"
