"""pnpm —— 高效的 Node.js 包管理器。"""

from __future__ import annotations

import json

from luna.managers._web import npm_search
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, SearchResult
from luna.registry import register
from luna.runner import Command, capture, search_timeout


def parse_pnpm_list_json(output: str) -> list[InstalledPackage]:
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        return []
    entries = data if isinstance(data, list) else [data]
    packages: list[InstalledPackage] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        dependencies = entry.get("dependencies")
        if not isinstance(dependencies, dict):
            continue
        for name in sorted(dependencies):
            info = dependencies[name]
            version = str(info.get("version", "")) if isinstance(info, dict) else ""
            key = f"{name}@{version}"
            if key in seen:
                continue
            seen.add(key)
            packages.append(InstalledPackage(name=name, version=version))
    return packages


@register
class PnpmManager(PackageManager):
    name = "pnpm"
    summary = "Node.js（pnpm）"
    executable = "pnpm"
    categories = ("js",)
    requires_root = False
    supports_global = True
    supports_dev = True
    capabilities = frozenset({"install", "uninstall", "search", "upgrade", "list", "info", "cache_clean"})

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["add"]
        if opts.global_:
            args.append("-g")
        elif opts.dev:
            args.append("-D")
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
        completed = capture([self.executable, "list", "-g", "--depth=0", "--json"])
        if not completed.stdout.strip():
            return []
        return parse_pnpm_list_json(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("view", package) for package in packages]

    def cache_clean(self) -> list[Command]:
        return [self.cmd("store", "prune")]
