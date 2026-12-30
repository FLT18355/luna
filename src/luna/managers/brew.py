"""brew —— Homebrew 包管理器。"""

from __future__ import annotations

from luna.managers._parsers import parse_brew_outdated_json
from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage, SearchResult
from luna.registry import register
from luna.runner import Command, capture, outdated_timeout, search_timeout


def parse_brew_search(output: str) -> list[SearchResult]:
    results: list[SearchResult] = []
    section = "formula"
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith("If you meant"):
            continue
        if line.startswith("==>"):
            section = "cask" if "Cask" in line else "formula"
            continue
        token = line.split()[0]
        if token in {"Warning:", "Error:"} or token.startswith("("):
            continue
        results.append(SearchResult(name=token, source=section))
    return results


def parse_brew_list(output: str) -> list[InstalledPackage]:
    packages: list[InstalledPackage] = []
    for raw in output.splitlines():
        parts = raw.split()
        if not parts:
            continue
        version = parts[1] if len(parts) > 1 else ""
        extra = " ".join(parts[2:]) if len(parts) > 2 else ""
        packages.append(InstalledPackage(name=parts[0], version=version, extra=extra))
    return packages


@register
class BrewManager(PackageManager):
    name = "brew"
    summary = "Homebrew"
    executable = "brew"
    categories = ("system",)
    requires_root = False
    capabilities = frozenset(
        {"install", "uninstall", "search", "update", "upgrade", "list", "info", "cache_clean", "outdated"}
    )

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("install", *opts.extra, *packages)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("uninstall", *opts.extra, *packages)]

    def update(self) -> list[Command]:
        return [self.cmd("update")]

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        return [self.cmd("upgrade", *opts.extra, *packages)]

    def search(self, query: str) -> list[SearchResult]:
        completed = capture(
            [self.executable, "search", query],
            timeout=search_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_brew_search(completed.stdout)

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture([self.executable, "list", "--versions"])
        if completed.returncode != 0:
            return []
        return parse_brew_list(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("info", *packages)]

    def outdated(self) -> list[OutdatedPackage]:
        completed = capture(
            [self.executable, "outdated", "--json=v2"],
            timeout=outdated_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_brew_outdated_json(completed.stdout)

    def cache_clean(self) -> list[Command]:
        return [self.cmd("cleanup")]
