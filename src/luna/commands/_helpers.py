"""子命令共用的小工具。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from difflib import get_close_matches
from typing import Any, TypeVar

import typer

from luna.catalog import MANAGER_NAME_TO_MODULE
from luna.errors import LunaError
from luna.managers.base import PackageManager
from luna.models import InstallOptions
from luna.registry import resolve_default, resolve_manager, split_spec
from luna.theme import warn

F = TypeVar("F", bound=Callable[..., Any])

# 允许把未知参数透传给底层包管理器
EXTRA_ARGS_CONTEXT: dict[str, Any] = {
    "allow_extra_args": True,
    "ignore_unknown_options": True,
}


def add_command(
    app: typer.Typer,
    name: str,
    aliases: tuple[str, ...] = (),
    **kwargs: Any,
) -> Callable[[F], F]:
    """注册命令及其隐藏别名。"""

    def decorator(func: F) -> F:
        app.command(name, **kwargs)(func)
        for alias in aliases:
            app.command(alias, hidden=True, **kwargs)(func)
        return func

    return decorator


def split_passthrough(args: list[str]) -> tuple[list[str], list[str]]:
    """把剩余参数分成包名和透传选项（以 - 开头）。"""
    packages: list[str] = []
    extra: list[str] = []
    for arg in args:
        if arg.startswith("-") and arg != "-":
            extra.append(arg)
        else:
            packages.append(arg)
    return packages, extra


def _complete_items(
    items: Iterable[tuple[str, str]], incomplete: str
) -> list[tuple[str, str]]:
    """按用户已输入的前缀过滤补全项（不区分大小写，喵~）。"""
    prefix = incomplete.lower()
    return [(value, help_text) for value, help_text in items if value.lower().startswith(prefix)]


def complete_manager(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """给 -m/--manager 和 luna use 提供管理器名补全。"""
    from luna.registry import all_managers

    # ctx / args 由 Typer 传入，这里只使用 incomplete
    del ctx, args
    items: list[tuple[str, str]] = []
    for cls in sorted(all_managers(), key=lambda item: item.name):
        status = "可用" if cls.available() else "未安装"
        items.append((cls.name, status))
    return _complete_items(items, incomplete)


def _config_key_items(keys: Iterable[str], *, include_settings: bool = True) -> list[tuple[str, str]]:
    from luna.config import CONFIG_COMMENTS, SETTINGS_KEYS

    items: list[tuple[str, str]] = []
    for key in keys:
        comment = CONFIG_COMMENTS.get(key, "").lstrip("# ")
        items.append((key, comment or "配置项"))
    if include_settings:
        for key in SETTINGS_KEYS:
            comment = CONFIG_COMMENTS.get(key, "").lstrip("# ")
            items.append((f"settings.{key}", comment or "settings 下的配置项"))
    return items


def complete_config_key(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全 config get 的配置项名称（包含 settings. 前缀写法）。"""
    from luna.config import CONFIG_KEYS

    del ctx, args
    return _complete_items(_config_key_items(CONFIG_KEYS), incomplete)


def complete_config_set_key(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全 config set 可修改的配置项名称。"""
    from luna.config import SETTABLE_KEYS

    del ctx, args
    return _complete_items(_config_key_items(SETTABLE_KEYS), incomplete)


def complete_config_list_key(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全 config add / remove 支持的列表型配置项。"""
    del ctx, args
    return _complete_items(
        [
            ("outdated_ignore", "忽略更新检查的包（包名 或 管理器:包名）"),
            ("settings.outdated_ignore", "settings 下的忽略规则"),
        ],
        incomplete,
    )


def complete_config_value(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """根据 config set 的键补全可选值。"""
    from luna.config import BOOL_KEYS, INT_KEYS, normalize_config_key

    key = ctx.params.get("key") if getattr(ctx, "params", None) else None
    if not isinstance(key, str) or not key.strip():
        return []
    normalized = normalize_config_key(key.strip())
    if normalized == "default":
        return complete_manager(ctx, args, incomplete)
    if normalized in BOOL_KEYS:
        return _complete_items(
            [("true", "开启"), ("false", "关闭")],
            incomplete,
        )
    if normalized in INT_KEYS:
        return _complete_items(
            [("0", "不限制 / 禁用")],
            incomplete,
        )
    if normalized == "outdated_ignore":
        try:
            from luna.config import load_config

            rules = load_config().outdated_ignore
        except LunaError:
            rules = []
        return _complete_items(((rule, "当前忽略规则") for rule in rules), incomplete)
    return []


def complete_ignore_rule(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全当前配置里的 outdated_ignore 规则。"""
    del ctx, args
    try:
        from luna.config import load_config

        rules = load_config().outdated_ignore
    except LunaError:
        rules = []
    return _complete_items(((rule, "当前忽略规则") for rule in rules), incomplete)


def complete_outdated_package(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """用更新检查缓存补全可升级包（同时提供包名与 管理器:包名 写法）。"""
    del ctx, args
    from luna.probe import read_outdated_cache

    try:
        cached = read_outdated_cache()
    except Exception:  # noqa: BLE001 - 补全失败时安静返回空列表
        return []
    if cached is None:
        return []
    _, managers = cached
    items: list[tuple[str, str]] = []
    bare_names: dict[str, int] = {}
    for manager_name in sorted(managers):
        for item in managers[manager_name]:
            bare_names[item.name] = bare_names.get(item.name, 0) + 1
    for manager_name in sorted(managers):
        for item in managers[manager_name]:
            version = f"{item.current or '?'} → {item.latest or '?'}"
            items.append((f"{manager_name}:{item.name}", version))
            if bare_names[item.name] == 1:
                items.append((item.name, f"{manager_name} · {version}"))
    return _complete_items(items, incomplete)


def complete_cache_section(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全 cache clear 的缓存分类。"""
    del ctx, args
    from luna.cache import CACHE_SECTIONS, SECTION_LABELS

    items = [(section, SECTION_LABELS.get(section, "缓存分类")) for section in CACHE_SECTIONS]
    items.append(("all", "全部 luna 缓存"))
    return _complete_items(items, incomplete)


def complete_cache_path_section(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全 cache path 的缓存分类。"""
    del ctx, args
    from luna.cache import CACHE_SECTIONS, SECTION_LABELS

    items = [(section, SECTION_LABELS.get(section, "缓存分类")) for section in CACHE_SECTIONS]
    return _complete_items(items, incomplete)


def _ctx_flag(ctx: Any, name: str) -> bool:
    """向上查找父上下文里的布尔开关（如 -p / -g 写在子命令前或后都可以）。"""
    current = ctx
    while current is not None:
        params = getattr(current, "params", None)
        if isinstance(params, dict) and params.get(name):
            return True
        current = getattr(current, "parent", None)
    return False


def _skill_scope_from_ctx(ctx: Any):
    from luna.skills.locations import global_scope, project_scope

    if _ctx_flag(ctx, "project"):
        return project_scope()
    return global_scope()


def complete_skill_name(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全当前 skills 作用域里已安装的 skill 名称。"""
    del args
    from luna.skills.locations import installed_skill_names

    try:
        scope = _skill_scope_from_ctx(ctx)
        names = installed_skill_names(scope)
    except Exception:  # noqa: BLE001 - 补全失败时安静返回空列表
        return []
    return _complete_items(((name, f"{scope.label}已安装") for name in names), incomplete)


def complete_skill_agent(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全 skills --agent 的取值：选项模式、内置 agent 和常用别名。"""
    del args
    from luna.skills.agents import ALIASES, agent_specs

    try:
        specs = agent_specs(_skill_scope_from_ctx(ctx))
    except Exception:  # noqa: BLE001
        specs = {}
    items: list[tuple[str, str]] = [
        ("auto", "自动链接到检测到的 agent"),
        ("all", "链接到全部已知 agent"),
        ("none", "不创建 agent 链接"),
    ]
    for key, spec in specs.items():
        items.append((key, spec.label))
    for alias, target in ALIASES.items():
        label = specs[target].label if target in specs else target
        items.append((alias, f"{label}（别名）"))
    return _complete_items(items, incomplete)


def _current_uv_project():
    from luna.uv_project import detect_uv_project

    try:
        return detect_uv_project()
    except Exception:  # noqa: BLE001 - 补全时不要因为项目文件出错而报错
        return None


def _dependency_name(spec: str) -> str:
    import re

    match = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
    return match.group(1) if match else spec.strip()


def complete_project_dependency(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全当前 uv 项目里的依赖名称。"""
    del ctx, args
    project = _current_uv_project()
    if project is None:
        return []
    items: dict[str, str] = {}
    for spec in project.dependencies:
        items.setdefault(_dependency_name(spec), "项目依赖")
    for extra, specs in project.optional_dependencies.items():
        for spec in specs:
            items.setdefault(_dependency_name(spec), f"额外依赖 · {extra}")
    for group, specs in project.dependency_groups.items():
        for spec in specs:
            items.setdefault(_dependency_name(spec), f"依赖组 · {group}")
    return _complete_items(items.items(), incomplete)


def complete_project_group(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全当前 uv 项目的依赖组名称。"""
    del ctx, args
    project = _current_uv_project()
    if project is None:
        return []
    items = [
        (name, f"{len(deps)} 个依赖")
        for name, deps in project.dependency_groups.items()
    ]
    return _complete_items(items, incomplete)


def complete_project_extra(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全当前 uv 项目的 optional extra 名称。"""
    del ctx, args
    project = _current_uv_project()
    if project is None:
        return []
    items = [
        (name, f"{len(deps)} 个依赖")
        for name, deps in project.optional_dependencies.items()
    ]
    return _complete_items(items, incomplete)


def complete_project_bump(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全 project version --bump 的语义版本级别。"""
    del ctx, args
    items = [
        ("major", "主版本号"),
        ("minor", "次版本号"),
        ("patch", "修订号"),
        ("stable", "稳定版"),
        ("alpha", "alpha 预发布"),
        ("beta", "beta 预发布"),
        ("rc", "rc 预发布"),
        ("post", "post 版本"),
        ("dev", "开发版本"),
    ]
    return _complete_items(items, incomplete)


def complete_vcs(ctx: Any, args: list[str], incomplete: str) -> list[tuple[str, str]]:
    """补全 project init --vcs 的取值。"""
    del ctx, args
    return _complete_items([("git", "初始化 Git 仓库"), ("none", "不初始化版本控制")], incomplete)


def ready_manager(name: str) -> PackageManager:
    """解析并确认管理器可用，返回实例。"""
    cls = resolve_manager(name)
    if not cls.available():
        raise LunaError(
            f"未检测到 {cls.name}（找不到命令 {cls.executable}），请先安装它；"
            "可运行 luna managers 查看当前可用的管理器。"
        )
    return cls()


def resolve_package_groups(
    packages: list[str],
    manager_name: str | None,
) -> list[tuple[str, list[str]]]:
    """按前缀 / --manager / 默认管理器把包分组，保持出现顺序。"""
    if not packages:
        raise LunaError("请至少指定一个包，例如：luna i ripgrep。")

    forced: str | None = None
    if manager_name:
        forced = resolve_manager(manager_name).name

    default_name: str | None = None
    groups: dict[str, list[str]] = {}
    for spec in packages:
        prefix, package = split_spec(spec)
        if prefix is None and ":" in spec:
            guess = get_close_matches(spec.split(":", 1)[0], MANAGER_NAME_TO_MODULE, n=1)
            if guess:
                warn(
                    f"没有叫 {spec.split(':', 1)[0]} 的包管理器，"
                    f"你是想用 {guess[0]}:{spec.split(':', 1)[1]} 吗？"
                    f"现在把 {spec} 当成普通包名处理。"
                )
        if forced and prefix and prefix != forced:
            raise LunaError(f"包 {spec} 指定了 {prefix}，与 --manager {forced} 冲突。")
        if forced:
            name = forced
        elif prefix:
            name = prefix
        else:
            if default_name is None:
                default_name = resolve_default()
            name = default_name
        groups.setdefault(name, []).append(package)
    return list(groups.items())


def auto_confirm(yes: bool) -> bool:
    """合并 -y 选项与配置里的 auto_confirm；配置读取失败时只按 -y 判断。"""
    if yes:
        return True
    try:
        from luna.config import load_config

        return load_config().auto_confirm
    except LunaError:
        return False


def warn_ignored_install_flags(mgr: PackageManager, opts: InstallOptions, *, trust: bool = True) -> None:
    """提示用户某些安装选项会被当前管理器忽略。"""
    if opts.global_ and not mgr.supports_global:
        warn(f"{mgr.name} 不支持全局安装选项，已忽略 --global。")
    if opts.dev and not mgr.supports_dev:
        warn(f"{mgr.name} 不支持开发依赖选项，已忽略 --dev。")
    if trust and opts.trust and not mgr.supports_trust:
        warn(f"{mgr.name} 不支持 --trust，已忽略。")
