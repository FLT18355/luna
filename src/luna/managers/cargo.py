"""cargo —— Rust 包管理器（已安装的二进制工具）。"""

from __future__ import annotations

from luna.managers._parsers import parse_cargo_install_list, parse_cargo_search
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, SearchResult
from luna.registry import register
from luna.runner import Command, capture, search_timeout


@register
class CargoManager(PackageManager):
    name = "cargo"
    summary = "Rust 二进制工具"
    executable = "cargo"
    categories = ("rust",)
    requires_root = False
    capabilities = frozenset({"install", "uninstall", "search", "list", "info"})

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("install", *opts.extra, *packages)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("uninstall", *opts.extra, *packages)]

    def search(self, query: str) -> list[SearchResult]:
        argv = [self.executable, "search", query, "--limit", "20"]
        completed = capture(argv, timeout=search_timeout(), raise_on_timeout=True)
        # 某些镜像配置会把 crates-io 替换掉，此时回退到官方 registry 再试一次
        if completed.returncode != 0 and "registry" in completed.stderr.lower():
            completed = capture(
                [*argv, "--registry", "crates-io"],
                timeout=search_timeout(),
                raise_on_timeout=True,
            )
        if completed.returncode != 0:
            return []
        return parse_cargo_search(completed.stdout)

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "install", "--list"])
        if completed.returncode != 0:
            return []
        return parse_cargo_install_list(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("info", package) for package in packages]
