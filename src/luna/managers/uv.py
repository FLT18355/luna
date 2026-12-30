"""uv —— Python 工具与项目管理。"""

from __future__ import annotations

import re

from luna.managers._parsers import parse_uv_outdated, parse_uv_tool_list
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage
from luna.registry import register
from luna.runner import Command, capture, outdated_timeout


@register
class UvManager(PackageManager):
    name = "uv"
    summary = "Python 工具（uv tool）"
    executable = "uv"
    categories = ("python",)
    requires_root = False
    supports_global = True
    capabilities = frozenset({"install", "uninstall", "upgrade", "list", "cache_clean", "outdated"})

    @classmethod
    def version(cls) -> str | None:
        completed = capture([cls.executable, "--version"])
        if completed.returncode != 0:
            return None
        match = re.search(r"uv\s+[\w.+-]+", completed.stdout)
        return match.group(0) if match is not None else None

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        # uv tool install 一次只能安装一个包，多个包时逐条执行
        return [self.cmd("tool", "install", *opts.extra, package) for package in packages]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("tool", "uninstall", *opts.extra, package) for package in packages]

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        if packages:
            return [self.cmd("tool", "upgrade", *opts.extra, *packages)]
        return [self.cmd("tool", "upgrade", "--all", *opts.extra)]

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "tool", "list"])
        if completed.returncode != 0:
            return []
        return parse_uv_tool_list(completed.stdout)

    def outdated(self) -> list[OutdatedPackage]:
        completed = capture(
            [self.executable, "tool", "list", "--outdated", "--show-version-specifiers"],
            timeout=outdated_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_uv_outdated(completed.stdout)

    def cache_clean(self) -> list[Command]:
        return [self.cmd("cache", "clean")]
