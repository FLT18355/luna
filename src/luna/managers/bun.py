"""bun —— Bun 的包管理器。"""

from __future__ import annotations

from luna.errors import LunaError
from luna.managers._parsers import parse_bun_ls, parse_bun_outdated
from luna.managers._web import npm_search
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage, SearchResult
from luna.registry import register
from luna.runner import Command, capture, outdated_timeout, search_timeout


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
    capabilities = frozenset(
        {"install", "uninstall", "search", "upgrade", "list", "info", "cache_clean", "outdated"}
    )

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
        return npm_search(query, source="npm", timeout=search_timeout())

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

    def outdated(self) -> list[OutdatedPackage]:
        completed = capture(
            [self.executable, "outdated", "-g"],
            timeout=outdated_timeout(),
            raise_on_timeout=True,
        )
        if not completed.stdout.strip():
            if completed.returncode != 0 and completed.stderr.strip():
                detail = completed.stderr.strip().splitlines()[-1]
                raise LunaError(f"bun outdated 失败：{detail}")
            return []
        return parse_bun_outdated(completed.stdout)

    def cache_clean(self) -> list[Command]:
        return [self.cmd("pm", "cache", "rm")]
