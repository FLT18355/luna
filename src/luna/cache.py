"""luna 自己的搜索缓存管理。"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from luna.models import SearchResult
from luna.paths import cache_dir


def search_cache_dir() -> Path:
    return cache_dir() / "search"


@dataclass
class CacheEntry:
    path: Path
    manager: str
    query: str
    created: float
    size: int
    results: int = 0

    @property
    def age(self) -> int:
        return max(0, int(time.time() - self.created))


def _safe_token(text: str) -> str:
    token = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")
    return token[:24] or "query"


def _entry_path(manager: str, query: str) -> Path:
    digest = hashlib.sha256(f"{manager}\0{query}".encode("utf-8")).hexdigest()[:16]
    return search_cache_dir() / f"{manager}-{_safe_token(query)}-{digest}.json"


def read_search_cache(manager: str, query: str, ttl: int) -> list[SearchResult] | None:
    """读取未过期的搜索缓存；不存在、损坏或过期时返回 None。"""
    if ttl <= 0:
        return None
    path = _entry_path(manager, query)
    if not path.exists():
        return None

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None
    created = data.get("created")
    if not isinstance(created, (int, float)) or time.time() - created > ttl:
        return None

    raw_results = data.get("results")
    if not isinstance(raw_results, list):
        return None
    results: list[SearchResult] = []
    for item in raw_results:
        result = SearchResult.from_dict(item)
        if result is not None:
            results.append(result)
    return results


def write_search_cache(manager: str, query: str, results: list[SearchResult]) -> None:
    path = _entry_path(manager, query)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "manager": manager,
            "query": query,
            "created": int(time.time()),
            "results": [result.to_dict() for result in results],
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        # 缓存写入失败不影响搜索结果本身
        pass


def list_entries() -> list[CacheEntry]:
    directory = search_cache_dir()
    if not directory.is_dir():
        return []

    entries: list[CacheEntry] = []
    for path in sorted(directory.glob("*.json")):
        try:
            stat = path.stat()
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        manager = str(data.get("manager", "?"))
        query = str(data.get("query", "?"))
        created = data.get("created")
        created = float(created) if isinstance(created, (int, float)) else stat.st_mtime
        raw_results = data.get("results")
        count = len(raw_results) if isinstance(raw_results, list) else 0
        entries.append(
            CacheEntry(
                path=path,
                manager=manager,
                query=query,
                created=created,
                size=stat.st_size,
                results=count,
            )
        )
    return entries


AUX_CACHE_FILES = ("probe.json", "versions.json", "outdated.json")


def _aux_cache_files() -> list[Path]:
    root = cache_dir()
    return [root / name for name in AUX_CACHE_FILES if (root / name).is_file()]


def cache_stats() -> tuple[int, int]:
    """返回 luna 缓存的文件数量和总字节数（含探测/版本/更新缓存）。"""
    directory = search_cache_dir()
    count = 0
    total = 0
    if directory.is_dir():
        for path in directory.iterdir():
            if not path.is_file():
                continue
            try:
                total += path.stat().st_size
            except OSError:
                continue
            count += 1
    for path in _aux_cache_files():
        try:
            total += path.stat().st_size
        except OSError:
            continue
        count += 1
    return count, total


def clear_cache() -> tuple[int, int]:
    """清空 luna 自己的缓存，返回 (删除文件数, 释放字节数)。"""
    directory = search_cache_dir()
    count, total = cache_stats()
    if directory.is_dir():
        for path in directory.iterdir():
            try:
                if path.is_file() or path.is_symlink():
                    path.unlink()
                elif path.is_dir():
                    shutil.rmtree(path)
            except OSError:
                continue
    for path in _aux_cache_files():
        try:
            path.unlink()
        except OSError:
            continue
    return count, total


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{num_bytes} B"
