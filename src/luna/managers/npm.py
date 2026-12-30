"""npm —— Node.js 包管理器。"""

from __future__ import annotations

import json

from luna.managers._parsers import parse_npm_outdated_json
from luna.managers._web import npm_search
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage, SearchResult
from luna.registry import register
from luna.runner import Command, capture, outdated_timeout, search_timeout


def parse_npm_list_json(output: str) -> list[InstalledPackage]:
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    dependencies = data.get("dependencies")
    if not isinstance(dependencies, dict):
        return []
    packages: list[InstalledPackage] = []
    for name in sorted(dependencies):
        info = dependencies[name]
        version = str(info.get("version", "")) if isinstance(info, dict) else ""
        packages.append(InstalledPackage(name=name, version=version))
    return packages


@register
class NpmManager(PackageManager):
    name = "npm"
    summary = "Node.js 包管理"
    executable = "npm"
    categories = ("js",)
    requires_root = False
    supports_global = True
    supports_dev = True
    capabilities = frozenset(
        {"install", "uninstall", "search", "upgrade", "list", "info", "cache_clean", "outdated"}
    )

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["install"]
        if opts.global_:
            args.append("-g")
        elif opts.dev:
            args.append("-D")
        args.extend(opts.extra)
        args.extend(packages)
        return [self.cmd(*args)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["uninstall"]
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
        completed = capture([self.executable, "list", "-g", "--depth=0", "--json"])
        if not completed.stdout.strip():
            return []
        return parse_npm_list_json(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("view", package) for package in packages]

    def outdated(self) -> list[OutdatedPackage]:
        # npm outdated 在有可升级包时返回码为 1，因此只检查 stdout 是否有 JSON
        completed = capture(
            [self.executable, "outdated", "-g", "--json"],
            timeout=outdated_timeout(),
            raise_on_timeout=True,
        )
        if not completed.stdout.strip():
            return []
        return parse_npm_outdated_json(completed.stdout)

    def cache_clean(self) -> list[Command]:
        return [self.cmd("cache", "clean", "--force")]
