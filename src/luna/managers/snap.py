"""snap —— Snap 包管理器。"""

from __future__ import annotations

import re

from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, SearchResult
from luna.registry import register
from luna.runner import Command, capture, search_timeout

_COLUMN_SPLIT = re.compile(r"\s{2,}")


def parse_snap_table(output: str, *, search: bool) -> list[SearchResult] | list[InstalledPackage]:
    """解析 snap find / snap list 的表格输出。"""
    results: list[SearchResult] = []
    packages: list[InstalledPackage] = []
    header_seen = False
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        columns = _COLUMN_SPLIT.split(line)
        if not header_seen and columns and columns[0].lower() == "name":
            header_seen = True
            continue
        if len(columns) < 2:
            continue
        if search:
            name = columns[0]
            version = columns[1]
            summary = " ".join(columns[4:]) if len(columns) > 4 else ""
            results.append(SearchResult(name=name, version=version, description=summary, source="snap"))
        else:
            name = columns[0]
            version = columns[1]
            packages.append(InstalledPackage(name=name, version=version))
    return results if search else packages


@register
class SnapManager(PackageManager):
    name = "snap"
    summary = "Snap 应用"
    executable = "snap"
    categories = ("universal",)
    requires_root = True
    capabilities = frozenset({"install", "uninstall", "search", "upgrade", "list", "info"})

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("install", *opts.extra, *packages)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("remove", *opts.extra, *packages)]

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("refresh", *opts.extra, *packages)]

    def search(self, query: str) -> list[SearchResult]:
        completed = capture(
            [self.executable, "find", query],
            timeout=search_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        parsed = parse_snap_table(completed.stdout, search=True)
        return parsed if isinstance(parsed, list) else []

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "list"])
        if completed.returncode != 0:
            return []
        parsed = parse_snap_table(completed.stdout, search=False)
        return parsed if isinstance(parsed, list) else []

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("info", *packages, sudo=False)]
