"""paru / yay —— 兼容 pacman 命令行的 AUR 助手。"""

from __future__ import annotations

from luna.managers._parsers import parse_pacman_outdated, parse_pacman_search
from luna.managers.base import PackageManager
from luna.managers.pacman import pacman_root_args, parse_pacman_qe
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage, SearchResult
from luna.registry import register
from luna.runner import Command, capture, outdated_timeout, search_timeout


class AurHelperManager(PackageManager):
    """paru 与 yay 共用的 pacman 兼容实现。"""

    categories = ("aur",)
    requires_root = False
    capabilities = frozenset(
        {"install", "uninstall", "search", "update", "upgrade", "list", "info", "cache_clean", "outdated"}
    )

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


@register
class ParuManager(AurHelperManager):
    name = "paru"
    summary = "Arch Linux AUR 助手"
    executable = "paru"


@register
class YayManager(AurHelperManager):
    name = "yay"
    summary = "Arch Linux AUR 助手"
    executable = "yay"
