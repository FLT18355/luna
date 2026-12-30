"""内置包管理器的基础元数据。

这个模块只包含常量，不导入任何第三方库或其他 luna 子模块，
方便欢迎页和自动探测等高频路径快速加载。
"""

from __future__ import annotations

# 延迟导入的适配器模块名（aur 模块同时注册 paru 和 yay）
MANAGER_MODULES = (
    "pacman",
    "aur",
    "apt",
    "dnf",
    "brew",
    "flatpak",
    "snap",
    "bun",
    "npm",
    "pnpm",
    "yarn",
    "pipx",
    "uv",
    "cargo",
    "mise",
)

# 管理器名称 -> 适配器模块名，用于按需只加载需要的管理器
MANAGER_NAME_TO_MODULE: dict[str, str] = {
    "pacman": "pacman",
    "paru": "aur",
    "yay": "aur",
    "apt": "apt",
    "dnf": "dnf",
    "brew": "brew",
    "flatpak": "flatpak",
    "snap": "snap",
    "bun": "bun",
    "npm": "npm",
    "pnpm": "pnpm",
    "yarn": "yarn",
    "pipx": "pipx",
    "uv": "uv",
    "cargo": "cargo",
    "mise": "mise",
}

# 未指定默认管理器时，自动探测的顺序：系统包管理器优先
DETECTION_ORDER = (
    "pacman",
    "paru",
    "yay",
    "apt",
    "dnf",
    "brew",
    "flatpak",
    "snap",
    "bun",
    "npm",
    "pnpm",
    "yarn",
    "pipx",
    "uv",
    "cargo",
    "mise",
)

# 管理器名称 -> 可执行文件名，用于快速检查可用性
MANAGER_EXECUTABLES: dict[str, str] = {
    "pacman": "pacman",
    "paru": "paru",
    "yay": "yay",
    "apt": "apt-get",
    "dnf": "dnf",
    "brew": "brew",
    "flatpak": "flatpak",
    "snap": "snap",
    "bun": "bun",
    "npm": "npm",
    "pnpm": "pnpm",
    "yarn": "yarn",
    "pipx": "pipx",
    "uv": "uv",
    "cargo": "cargo",
    "mise": "mise",
}
