"""包管理器抽象基类。"""

from __future__ import annotations

import shutil
from typing import ClassVar

from luna.errors import LunaError
from luna.models import InstalledPackage, InstallOptions, OutdatedPackage, SearchResult
from luna.runner import Command, capture

ACTION_LABELS: dict[str, str] = {
    "install": "安装",
    "uninstall": "卸载",
    "search": "搜索",
    "update": "刷新包索引",
    "upgrade": "升级",
    "list": "列出已安装的包",
    "info": "查看包信息",
    "cache_clean": "清理缓存",
    "outdated": "检查可升级的包",
}


class PackageManager:
    """所有包管理器适配器的基类。"""

    name: ClassVar[str] = ""
    summary: ClassVar[str] = ""
    executable: ClassVar[str] = ""
    aliases: ClassVar[tuple[str, ...]] = ()
    categories: ClassVar[tuple[str, ...]] = ()
    requires_root: ClassVar[bool] = False
    supports_global: ClassVar[bool] = False
    supports_dev: ClassVar[bool] = False
    supports_trust: ClassVar[bool] = False
    capabilities: ClassVar[frozenset[str]] = frozenset({"install"})

    @classmethod
    def available(cls) -> bool:
        return shutil.which(cls.executable) is not None

    @classmethod
    def version(cls) -> str | None:
        """探测管理器版本，取版本输出第一行。"""
        for argv in ([cls.executable, "--version"], [cls.executable, "-V"], [cls.executable, "version"]):
            completed = capture(argv)
            if completed.returncode == 127:
                return None
            if completed.returncode != 0:
                continue
            text = (completed.stdout or completed.stderr).strip()
            if text:
                return text.splitlines()[0].strip()
        return None

    @classmethod
    def supports(cls, action: str) -> bool:
        return action in cls.capabilities

    def require(self, action: str) -> None:
        if not self.supports(action):
            label = ACTION_LABELS.get(action, action)
            raise LunaError(f"{self.name} 不支持{label}。")

    def cmd(self, *args: str, sudo: bool | None = None) -> Command:
        use_sudo = self.requires_root if sudo is None else sudo
        return Command([self.executable, *args], sudo=use_sudo)

    # ---- 需要子类实现的操作 ----

    def install(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        self.require("install")
        raise NotImplementedError

    def uninstall(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        self.require("uninstall")
        raise NotImplementedError

    def update(self) -> list[Command]:
        self.require("update")
        raise NotImplementedError

    def upgrade(self, packages: list[str], opts: InstallOptions) -> list[Command]:
        self.require("upgrade")
        raise NotImplementedError

    def search(self, query: str) -> list[SearchResult]:
        self.require("search")
        raise NotImplementedError

    def list_installed(self) -> list[InstalledPackage]:
        self.require("list")
        raise NotImplementedError

    def info(self, packages: list[str]) -> list[Command]:
        self.require("info")
        raise NotImplementedError

    def cache_clean(self) -> list[Command]:
        self.require("cache_clean")
        raise NotImplementedError

    def outdated(self) -> list[OutdatedPackage]:
        self.require("outdated")
        raise NotImplementedError
