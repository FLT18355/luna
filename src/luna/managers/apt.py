"""apt —— Debian / Ubuntu 包管理器。"""

from __future__ import annotations

from luna.managers._parsers import (
    parse_apt_outdated,
    parse_apt_search,
    parse_dpkg_query,
)
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage, SearchResult
from luna.registry import register
from luna.runner import Command, capture, outdated_timeout, search_timeout


@register
class AptManager(PackageManager):
    name = "apt"
    summary = "Debian / Ubuntu"
    executable = "apt-get"
    categories = ("system",)
    requires_root = True
    capabilities = frozenset(
        {"install", "uninstall", "search", "update", "upgrade", "list", "info", "cache_clean", "outdated"}
    )

    def _yes(self, opts: InstallOptions) -> list[str]:
        return ["-y"] if opts.yes else []

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("install", *self._yes(opts), *opts.extra, *packages)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("remove", *self._yes(opts), *opts.extra, *packages)]

    def update(self) -> list[Command]:
        return [self.cmd("update")]

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        if packages:
            return [self.cmd("install", "--only-upgrade", *self._yes(opts), *opts.extra, *packages)]
        return [self.cmd("upgrade", *self._yes(opts), *opts.extra)]

    def search(self, query: str) -> list[SearchResult]:
        completed = capture(
            ["apt-cache", "search", *query.split()],
            timeout=search_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_apt_search(completed.stdout)

    def list_installed(self) -> list[InstalledPackage]:
        fmt = r"${Package}\t${Version}\t${binary:Summary}\n"
        completed = capture(["dpkg-query", "-W", f"-f={fmt}"])
        if completed.returncode != 0:
            return []
        return parse_dpkg_query(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [Command(["apt-cache", "show", *packages])]

    def outdated(self) -> list[OutdatedPackage]:
        completed = capture(
            ["apt", "list", "--upgradable"],
            timeout=outdated_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_apt_outdated(completed.stdout)

    def cache_clean(self) -> list[Command]:
        return [self.cmd("clean")]
