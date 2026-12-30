"""flatpak —— Linux 通用应用分发。"""

from __future__ import annotations

from luna.managers.base import PackageManager
from luna.models import InstalledPackage, InstallOptions, SearchResult
from luna.registry import register
from luna.runner import Command, capture, search_timeout


def parse_flatpak_search(output: str) -> list[SearchResult]:
    results: list[SearchResult] = []
    for raw in output.splitlines():
        line = raw.rstrip("\n")
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        application = parts[0].strip()
        version = parts[1].strip() if len(parts) > 1 else ""
        description = parts[2].strip() if len(parts) > 2 else ""
        remotes = parts[3].strip() if len(parts) > 3 else ""
        if not application or application.lower() == "application":
            continue
        results.append(
            SearchResult(
                name=application,
                version=version,
                description=description,
                source=remotes,
            )
        )
    return results


def parse_flatpak_list(output: str) -> list[InstalledPackage]:
    packages: list[InstalledPackage] = []
    for raw in output.splitlines():
        if not raw.strip():
            continue
        parts = raw.split("\t")
        application = parts[0].strip()
        if not application or application.lower() == "application":
            continue
        version = parts[1].strip() if len(parts) > 1 else ""
        name = parts[2].strip() if len(parts) > 2 else ""
        packages.append(InstalledPackage(name=application, version=version, extra=name))
    return packages


@register
class FlatpakManager(PackageManager):
    name = "flatpak"
    summary = "Flatpak 应用"
    executable = "flatpak"
    categories = ("universal",)
    requires_root = False
    capabilities = frozenset(
        {"install", "uninstall", "search", "update", "upgrade", "list", "info", "cache_clean"}
    )

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["install"] + (["-y"] if opts.yes else []) + opts.extra + packages
        return [self.cmd(*args)]

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["uninstall"] + (["-y"] if opts.yes else []) + opts.extra + packages
        return [self.cmd(*args)]

    def update(self) -> list[Command]:
        # 刷新 AppStream 元数据
        return [self.cmd("update", "--appstream")]

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        args = ["update"] + (["-y"] if opts.yes else []) + opts.extra + packages
        return [self.cmd(*args)]

    def search(self, query: str) -> list[SearchResult]:
        completed = capture(
            [
                self.executable,
                "search",
                "--columns=application,version,description,remotes",
                query,
            ],
            timeout=search_timeout(),
            raise_on_timeout=True,
        )
        if completed.returncode != 0:
            return []
        return parse_flatpak_search(completed.stdout)

    def list_installed(self) -> list[InstalledPackage]:
        completed = capture(
            [self.executable, "list", "--app", "--columns=application,version,name"]
        )
        if completed.returncode != 0:
            return []
        return parse_flatpak_list(completed.stdout)

    def info(self, packages: list[str]) -> list[Command]:
        return [self.cmd("info", *packages)]

    def cache_clean(self) -> list[Command]:
        # repair 会清理未被引用的本地对象；系统安装需要 root 权限
        return [self.cmd("repair", sudo=True)]
