"""dnf —— Fedora / RHEL 系包管理器。"""

from __future__ import annotations

import re

from luna.managers._parsers import parse_dnf_search
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, SearchResult
from luna.registry import register
from luna.runner import Command, capture, search_timeout

_ARCH_SUFFIX = re.compile(r"\.(x86_64|aarch64|noarch|i686|armv7hl|ppc64le|s390x|riscv64)$")


def parse_dnf_list_installed(output: str) -> list[InstalledPackage]:
    packages: list[InstalledPackage] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith(("Installed Packages", "Available Packages", "Last metadata")):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        name = _ARCH_SUFFIX.sub("", parts[0])
        packages.append(InstalledPackage(name=name, version=parts[1]))
    return packages


@register
class DnfManager(PackageManager):
    name = "dnf"
    summary = "Fedora / RHEL"
    executable = "dnf"
    categories = ("system",)
    requires_root = True
    capabilities = frozenset(
        {"install", "uninstall", "search", "update", "upgrade", "list", "info", "cache_clean"}
    )

    def _yes(self, opts: InstallOptions) -> list[str]:
        return ["-y"] if opts.yes else []

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("install", *self._yes(opts), *opts.extra, *packages)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("remove", *self._yes(opts), *opts.extra, *packages)]

    def update(self) -> list[Command]:
        return [self.cmd("makecache")]

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("upgrade", *self._yes(opts), *opts.extra, *packages)]

    def search(self, query: str) -> list[SearchResult]:
        completed = capture(
            [self.executable, "search", *query.split()],
            timeout=search_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_dnf_search(completed.stdout)

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "list", "--installed"])
        if completed.returncode != 0:
            return []
        return parse_dnf_list_installed(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("info", *packages, sudo=False)]

    def cache_clean(self) -> list[Command]:
        return [self.cmd("clean", "all")]
