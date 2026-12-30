"""luna 执行过的底层命令历史（JSON Lines 格式）。"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from luna.errors import LunaError
from luna.paths import state_dir


def history_path() -> Path:
    return state_dir() / "history.jsonl"


@dataclass
class HistoryEntry:
    time: float
    argv: list[str]

    @property
    def when(self) -> str:
        return datetime.fromtimestamp(self.time).strftime("%Y-%m-%d %H:%M:%S")


def record_command(argv: list[str]) -> None:
    """记录一条真正执行的底层命令，失败时静默忽略。"""
    try:
        from luna.config import load_config

        if not load_config().history_enabled:
            return
        path = history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"time": int(time.time()), "argv": argv}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except (OSError, LunaError):
        pass


def _entry_from_line(line: str) -> HistoryEntry | None:
    line = line.strip()
    if not line:
        return None
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    raw_time = data.get("time")
    raw_argv = data.get("argv")
    if not isinstance(raw_time, (int, float)) or not isinstance(raw_argv, list):
        return None
    argv = [str(item) for item in raw_argv if isinstance(item, (str, int, float))]
    if not argv:
        return None
    return HistoryEntry(time=float(raw_time), argv=argv)


def read_history() -> list[HistoryEntry]:
    path = history_path()
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise LunaError(f"无法读取历史记录 {path}：{exc}") from exc

    entries: list[HistoryEntry] = []
    for line in lines:
        entry = _entry_from_line(line)
        if entry is not None:
            entries.append(entry)
    return entries


def last_entry() -> HistoryEntry | None:
    """轻量读取最后一条历史记录，只读文件末尾一小段。"""
    path = history_path()
    if not path.exists():
        return None
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 8192))
            chunk = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(chunk.splitlines()):
        entry = _entry_from_line(line)
        if entry is not None:
            return entry
    return None


def clear_history() -> int:
    path = history_path()
    if not path.exists():
        return 0
    count = len(read_history())
    try:
        path.unlink()
    except OSError as exc:
        raise LunaError(f"无法清空历史记录 {path}：{exc}") from exc
    return count
