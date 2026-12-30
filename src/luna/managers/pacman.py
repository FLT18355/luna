"""pacman —— Arch Linux 官方仓库包管理器。"""

from __future__ import annotations

import re

from luna.managers._parsers import parse_pacman_outdated, parse_pacman_search
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage, SearchResult
from luna.registry import register
from luna.runner import Command, capture, outdated_timeout, search_timeout


def parse_pacman_qe(output: str) -> list[InstalledPackage]:
    """解析 ``pacman -Qe`` 的 name version 输出。"""
    packages: list[InstalledPackage] = []
    for raw in output.splitlines():
        parts = raw.split()
        if len(parts) < 2:
            continue
        packages.append(InstalledPackage(name=parts[0], version=parts[1]))
    return packages


def pacman_root_args(opts: InstallOptions) -> list[str]:
    args: list[str] = []
    if opts.yes:
        args.append("--noconfirm")
    args.extend(opts.extra)
    return args


@register
class PacmanManager(PackageManager):
    name = "pacman"
    summary = "Arch Linux 官方仓库"
    executable = "pacman"
    categories = ("system",)
    requires_root = True
    capabilities = frozenset(
        {"install", "uninstall", "search", "update", "upgrade", "list", "info", "cache_clean", "outdated"}
    )

    @classmethod
    def version(cls) -> str | None:
        # pacman --version 第一行是 ASCII 标志，直接提取 "Pacman vX.Y.Z"
        completed = capture([cls.executable, "--version"])
        if completed.returncode != 0:
            return None
        match = re.search(r"Pacman v[\w.+-]+", completed.stdout)
        return match.group(0) if match is not None else None

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["-S", "--needed", *pacman_root_args(opts), *packages]
        return [self.cmd(*args)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["-Rns", *pacman_root_args(opts), *packages]
        return [self.cmd(*args)]

    def update(self) -> list[Command]:
        return [self.cmd("-Sy")]

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        if packages:
            return [self.cmd("-S", "--needed", *pacman_root_args(opts), *packages)]
        return [self.cmd("-Syu", *pacman_root_args(opts))]

    def search(self, query: str) -> list[SearchResult]:
        completed = capture(
            [self.executable, "-Ss", *query.split()],
            timeout=search_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_pacman_search(completed.stdout)

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "-Qe"])
        if completed.returncode != 0:
            return []
        return parse_pacman_qe(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("-Si", *packages, sudo=False)]

    def outdated(self) -> list[OutdatedPackage]:
        completed = capture(
            [self.executable, "-Qu"],
            timeout=outdated_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_pacman_outdated(completed.stdout)

    def cache_clean(self) -> list[Command]:
        return [self.cmd("-Sc", "--noconfirm")]
