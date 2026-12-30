"""mise —— 开发工具版本与环境管理器。"""

from __future__ import annotations

import re

from luna.managers._parsers import (
    parse_mise_ls_json,
    parse_mise_outdated_json,
    parse_mise_search,
)
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage, SearchResult
from luna.registry import register
from luna.runner import Command, capture, outdated_timeout, search_timeout


@register
class MiseManager(PackageManager):
    name = "mise"
    summary = "开发工具版本管理"
    executable = "mise"
    categories = ("version",)
    requires_root = False
    supports_global = True
    capabilities = frozenset(
        {"install", "uninstall", "search", "upgrade", "list", "info", "cache_clean", "outdated"}
    )

    @classmethod
    def version(cls) -> str | None:
        completed = capture([cls.executable, "--version"])
        if completed.returncode != 0:
            return None
        match = re.search(r"\d{4}\.\d+\.\d+(?:[-.\w]+)?", completed.stdout)
        return f"mise {match.group(0)}" if match is not None else None

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["use"]
        if opts.global_:
            args.append("-g")
        if opts.yes:
            args.append("-y")
        args.extend(opts.extra)
        args.extend(packages)
        return [self.cmd(*args)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["unuse"]
        if opts.global_:
            args.append("-g")
        args.extend(opts.extra)
        args.extend(packages)
        return [self.cmd(*args)]

    def search(self, query: str) -> list[SearchResult]:
        completed = capture(
            [self.executable, "search", query],
            timeout=search_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_mise_search(completed.stdout)

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["upgrade"]
        if opts.global_:
            args.append("-g")
        if opts.yes:
            args.append("-y")
        args.extend(opts.extra)
        args.extend(packages)
        return [self.cmd(*args)]

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "ls", "--json"])
        if completed.returncode != 0:
            return []
        return parse_mise_ls_json(completed.stdout)

    def outdated(self) -> list[OutdatedPackage]:
        completed = capture(
            [self.executable, "outdated", "--json"],
            timeout=outdated_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_mise_outdated_json(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        # mise 没有 info 子命令，用 ls-remote 展示可安装的版本列表
        return [self.cmd("ls-remote", package) for package in packages]

    def cache_clean(self) -> list[Command]:
        return [self.cmd("cache", "clear")]
