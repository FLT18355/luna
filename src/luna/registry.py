"""包管理器注册表与名称解析。"""

from __future__ import annotations

from importlib import import_module

from luna.catalog import DETECTION_ORDER, MANAGER_MODULES, MANAGER_NAME_TO_MODULE
from luna.errors import LunaError
from luna.managers.base import PackageManager

_MANAGER_MODULES = MANAGER_MODULES

_MANAGERS: dict[str, type[PackageManager]] = {}
_ALIASES: dict[str, str] = {}
_ORDER: list[str] = []
_LOADED = False


def _load_module(module: str) -> None:
    import_module(f"luna.managers.{module}")


def load_all() -> None:
    """导入所有内置管理器模块并完成注册。"""
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    for module in _MANAGER_MODULES:
        _load_module(module)


def register(cls: type[PackageManager]) -> type[PackageManager]:
    """注册一个包管理器类的装饰器。"""
    if not cls.name:
        raise ValueError(f"{cls.__name__} 缺少 name")
    if cls.name not in _MANAGERS:
        _ORDER.append(cls.name)
    _MANAGERS[cls.name] = cls
    for alias in cls.aliases:
        _ALIASES[alias] = cls.name
    return cls


def all_managers() -> list[type[PackageManager]]:
    load_all()
    return [_MANAGERS[name] for name in _ORDER]


def manager_names() -> list[str]:
    # 直接使用目录里的完整名称列表，不必为了给出错误提示而加载全部适配器
    return list(MANAGER_NAME_TO_MODULE)


def get_manager(name: str) -> type[PackageManager] | None:
    key = name.strip().lower()
    target = _ALIASES.get(key)
    if target is not None:
        key = target
    if key in _MANAGERS:
        return _MANAGERS[key]
    module = MANAGER_NAME_TO_MODULE.get(key)
    if module is None:
        return None
    _load_module(module)
    return _MANAGERS.get(key)


def resolve_manager(name: str) -> type[PackageManager]:
    cls = get_manager(name)
    if cls is None:
        import difflib

        names = manager_names()
        matches = difflib.get_close_matches(name.strip().lower(), names, n=1, cutoff=0.6)
        hint = f"，你是不是想输入 {matches[0]}？" if matches else ""
        raise LunaError(f"未知的包管理器：{name}{hint}（支持：{', '.join(names)}）")
    return cls


def split_spec(spec: str) -> tuple[str | None, str]:
    """解析 ``manager:package`` 形式的前缀，返回 (管理器名, 包名)。

    冒号前不是已知管理器名时，整段都当作包名。
    """
    if ":" in spec:
        prefix, rest = spec.split(":", 1)
        if prefix and rest:
            cls = get_manager(prefix)
            if cls is not None:
                return cls.name, rest
    return None, spec


def detect_default() -> str | None:
    """自动探测一个可用的管理器（不读取配置）。"""
    from luna.probe import scan_available

    available = scan_available()
    for name in DETECTION_ORDER:
        if available.get(name):
            cls = get_manager(name)
            if cls is not None:
                return cls.name
    return None


def resolve_default() -> str:
    """返回当前默认管理器名；配置的默认不可用时给出明确错误。"""
    from luna.config import load_config

    config = load_config()

    if config.default:
        cls = get_manager(config.default)
        if cls is None:
            raise LunaError(f"配置中的默认管理器 {config.default} 不受支持，请运行 luna use 重新设置。")
        if not cls.available():
            raise LunaError(
                f"默认管理器 {config.default} 不可用（找不到命令 {cls.executable}），请运行 luna use 切换。"
            )
        return cls.name

    for name in config.enabled:
        cls = get_manager(name)
        if cls is not None and cls.available():
            return cls.name

    detected = detect_default()
    if detected is None:
        raise LunaError("没有检测到任何可用的包管理器，请先安装一个。")
    return detected
