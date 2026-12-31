"""skills.sh 远程搜索。"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from luna.errors import LunaError

SEARCH_ENDPOINT = "https://skills.sh/api/search"


@dataclass
class RemoteSkill:
    id: str
    source: str
    skill_id: str
    name: str
    installs: int = 0

    @property
    def install_command(self) -> str:
        return f"luna skills add {self.source} --skill {self.skill_id}"

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "source": self.source,
            "skillId": self.skill_id,
            "name": self.name,
            "installs": self.installs,
            "install": self.install_command,
        }


def _timeout() -> float:
    raw = os.environ.get("LUNA_SKILLS_SEARCH_TIMEOUT")
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return 15.0


def search_remote(query: str, *, limit: int = 20) -> list[RemoteSkill]:
    """在 skills.sh 上搜索 skills。"""
    text = query.strip()
    if not text:
        raise LunaError("请输入搜索关键词，例如：luna skills search git。")
    url = f"{SEARCH_ENDPOINT}?{urllib.parse.urlencode({'q': text})}"
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "luna-skills (+https://github.com/FLT18355/luna)",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=_timeout()) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LunaError(f"搜索 skills.sh 失败：{exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LunaError("skills.sh 返回了无法解析的结果。") from exc

    if not isinstance(payload, dict):
        raise LunaError("skills.sh 返回了无法解析的结果。")
    raw_items = payload.get("skills")
    if not isinstance(raw_items, list):
        raw_items = []

    results: list[RemoteSkill] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        source = item.get("source")
        skill_id = item.get("skillId") or item.get("name")
        name = item.get("name") or skill_id
        if not isinstance(source, str) or not isinstance(skill_id, str):
            continue
        if not isinstance(name, str):
            name = skill_id
        installs = item.get("installs")
        installs_count = installs if isinstance(installs, (int, float)) else 0
        item_id = item.get("id")
        results.append(
            RemoteSkill(
                id=item_id if isinstance(item_id, str) else f"{source}/{skill_id}",
                source=source,
                skill_id=skill_id,
                name=name,
                installs=int(installs_count),
            )
        )
    if limit > 0:
        results = results[:limit]
    return results
