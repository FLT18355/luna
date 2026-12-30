"""yarn —— Node.js 包管理器。"""

from __future__ import annotations

from luna.managers._parsers import parse_yarn_global_list
from luna.managers._web import npm_search
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, SearchResult
from luna.registry import register
from luna.runner import Command, capture, search_timeout


@register
class YarnManager(PackageManager):
    name = "yarn"
    summary = "Yarn（Node.js）"
    executable = "yarn"
    categories = ("js",)
    requires_root = False
    supports_global = True
    supports_dev = True
    capabilities = frozenset({"install", "uninstall", "search", "upgrade", "list", "info", "cache_clean"})

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        if opts.global_:
            args = ["global", "add", *opts.extra, *packages]
        else:
            args = ["add"]
            if opts.dev:
                args.append("-D")
            args.extend(opts.extra)
            args.extend(packages)
        return [self.cmd(*args)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        if opts.global_:
            args = ["global", "remove", *opts.extra, *packages]
        else:
            args = ["remove", *opts.extra, *packages]
        return [self.cmd(*args)]

    def search(self, query: str) -> list[SearchResult]:
        return npm_search(query, source="npm", timeout=search_timeout())

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        if opts.global_:
            args = ["global", "upgrade", *opts.extra, *packages]
        else:
            args = ["upgrade", *opts.extra, *packages]
        return [self.cmd(*args)]

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "global", "list"])
        if completed.returncode != 0:
            return []
        return parse_yarn_global_list(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("info", package) for package in packages]

    def cache_clean(self) -> list[Command]:
        return [self.cmd("cache", "clean")]
