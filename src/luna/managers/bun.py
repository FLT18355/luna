"""bun —— Bun 的包管理器。"""

from __future__ import annotations

from luna.managers._parsers import parse_bun_ls
from luna.managers._web import npm_search
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, SearchResult
from luna.registry import register
from luna.runner import Command, capture


@register
class BunManager(PackageManager):
    name = "bun"
    summary = "Bun（npm 兼容）"
    executable = "bun"
    categories = ("js",)
    requires_root = False
    supports_global = True
    supports_dev = True
    supports_trust = True
    capabilities = frozenset({"install", "uninstall", "search", "upgrade", "list", "info", "cache_clean"})

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["add"]
        if opts.global_:
            args.append("-g")
        if opts.dev and not opts.global_:
            args.append("-d")
        if opts.trust:
            args.append("--trust")
        args.extend(opts.extra)
        args.extend(packages)
        return [self.cmd(*args)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["remove"]
        if opts.global_:
            args.append("-g")
        args.extend(opts.extra)
        args.extend(packages)
        return [self.cmd(*args)]

    def search(self, query: str) -> list[SearchResult]:
        return npm_search(query, source="npm")

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["update"]
        if opts.global_:
            args.append("-g")
        args.extend(opts.extra)
        args.extend(packages)
        return [self.cmd(*args)]

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "pm", "ls", "-g"])
        if completed.returncode != 0:
            return []
        return parse_bun_ls(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("info", *packages)]

    def cache_clean(self) -> list[Command]:
        return [self.cmd("pm", "cache", "rm")]
