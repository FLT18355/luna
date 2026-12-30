"""基于 registry API 的搜索辅助（npm 系包管理器共用）。"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from luna.errors import LunaError
from luna.models import SearchResult

NPM_REGISTRY = "https://registry.npmjs.org"


def _get_json(url: str, timeout: float | None = 10.0) -> dict:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "luna-cli", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LunaError(f"请求 registry 失败：{exc}") from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LunaError("registry 返回了无法解析的响应。") from exc
    if not isinstance(data, dict):
        raise LunaError("registry 返回了意外的响应格式。")
    return data


def npm_search(
    query: str,
    *,
    source: str = "npm",
    limit: int = 20,
    timeout: float | None = 10.0,
) -> list[SearchResult]:
    """在 npm registry 中搜索包。"""
    params = urllib.parse.urlencode({"text": query, "size": limit})
    data = _get_json(f"{NPM_REGISTRY}/-/v1/search?{params}", timeout=timeout)

    results: list[SearchResult] = []
    objects = data.get("objects")
    if not isinstance(objects, list):
        return results
    for obj in objects:
        if not isinstance(obj, dict):
            continue
        package = obj.get("package")
        if not isinstance(package, dict):
            continue
        name = package.get("name")
        if not isinstance(name, str) or not name:
            continue
        results.append(
            SearchResult(
                name=name,
                version=str(package.get("version", "") or ""),
                description=str(package.get("description", "") or ""),
                source=source,
            )
        )
    return results
