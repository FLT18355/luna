"""包管理器之间共享的数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class InstallOptions:
    """安装 / 卸载 / 升级时的通用选项。"""

    global_: bool = False
    dev: bool = False
    trust: bool = False
    yes: bool = False
    extra: list[str] = field(default_factory=list)


@dataclass
class SearchResult:
    """搜索结果。"""

    name: str
    version: str = ""
    description: str = ""
    source: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: object) -> SearchResult | None:
        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            return None
        return cls(
            name=data["name"],
            version=str(data.get("version", "") or ""),
            description=str(data.get("description", "") or ""),
            source=str(data.get("source", "") or ""),
        )


@dataclass
class InstalledPackage:
    """已安装的包。"""

    name: str
    version: str = ""
    extra: str = ""


@dataclass
class OutdatedPackage:
    """可升级的包。"""

    name: str
    current: str = ""
    latest: str = ""
    extra: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "current": self.current,
            "latest": self.latest,
            "extra": self.extra,
        }

    @classmethod
    def from_dict(cls, data: object) -> OutdatedPackage | None:
        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            return None
        return cls(
            name=data["name"],
            current=str(data.get("current", "") or ""),
            latest=str(data.get("latest", "") or ""),
            extra=str(data.get("extra", "") or ""),
        )
