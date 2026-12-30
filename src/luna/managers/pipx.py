"""pipx —— Python 应用隔离安装工具。"""

from __future__ import annotations

import json

from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions
from luna.registry import register
from luna.runner import Command, capture


def parse_pipx_list_json(output: str) -> list[InstalledPackage]:
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    venvs = data.get("venvs")
    if not isinstance(venvs, dict):
        return []
    packages: list[InstalledPackage] = []
    for name in sorted(venvs):
        info = venvs[name]
        version = ""
        summary = ""
        if isinstance(info, dict):
            metadata = info.get("metadata")
            if isinstance(metadata, dict):
                main_package = metadata.get("main_package")
                if isinstance(main_package, dict):
                    version = str(main_package.get("package_version", "") or "")
                    summary = str(main_package.get("summary", "") or "")
        packages.append(InstalledPackage(name=name, version=version, extra=summary))
    return packages


@register
class PipxManager(PackageManager):
    name = "pipx"
    summary = "Python CLI 应用"
    executable = "pipx"
    categories = ("python",)
    requires_root = False
    capabilities = frozenset({"install", "uninstall", "upgrade", "list", "cache_clean"})

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("install", *opts.extra, *packages)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("uninstall", *opts.extra, *packages)]

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        if packages:
            return [self.cmd("upgrade", *opts.extra, package) for package in packages]
        return [self.cmd("upgrade-all", *opts.extra)]

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "list", "--json"])
        if not completed.stdout.strip():
            return []
        return parse_pipx_list_json(completed.stdout)

    def cache_clean(self) -> list[Command]:
        return [self.cmd("cache", "purge")]
