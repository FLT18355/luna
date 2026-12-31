"""outdated 的忽略规则解析与匹配。

规则写法：``包名`` 忽略所有管理器里的同名包，``管理器:包名`` 只忽略
指定管理器的包；两边都支持 ``*``、``?`` 通配符（使用 fnmatch 语法）。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from fnmatch import fnmatchcase

from luna.errors import LunaError
from luna.models import OutdatedPackage


def normalize_rule(raw: str) -> str:
    """规范化单条忽略规则，非法规则抛出 LunaError。"""
    rule = raw.strip()
    if not rule:
        raise LunaError("忽略规则不能为空。")
    if any(char.isspace() for char in rule):
        raise LunaError(f"忽略规则不能包含空白：{raw!r}")
    if ":" in rule:
        manager, package = rule.split(":", 1)
        manager = manager.strip().lower()
        package = package.strip()
        if not manager or not package:
            raise LunaError(
                f"忽略规则 {raw!r} 无效，应为 包名 或 管理器:包名（例如 uv:luna）。"
            )
        return f"{manager}:{package}"
    return rule


def parse_ignore_rules(values: Iterable[str] | str) -> list[str]:
    """解析多值 / 逗号分隔 / 配置里的忽略规则，去重并保持顺序。"""
    if isinstance(values, str):
        values = [values]
    rules: list[str] = []
    for value in values:
        for part in value.replace(",", " ").split():
            rule = normalize_rule(part)
            if rule not in rules:
                rules.append(rule)
    return rules


def rule_matches(manager: str, package: str, rule: str) -> bool:
    manager_name = manager.lower()
    if ":" in rule:
        rule_manager, rule_package = rule.split(":", 1)
        if not fnmatchcase(manager_name, rule_manager.lower()):
            return False
    else:
        rule_package = rule
    return fnmatchcase(package, rule_package)


def is_ignored(manager: str, package: str, rules: Iterable[str]) -> bool:
    return any(rule_matches(manager, package, rule) for rule in rules)


def split_ignored(
    managers: Mapping[str, Iterable[OutdatedPackage]],
    rules: Iterable[str],
) -> tuple[dict[str, list[OutdatedPackage]], list[tuple[str, OutdatedPackage]]]:
    """拆分为保留结果和被忽略条目，保持管理器与包的原有顺序。"""
    active_rules = list(rules)
    kept: dict[str, list[OutdatedPackage]] = {}
    ignored: list[tuple[str, OutdatedPackage]] = []
    for name, items in managers.items():
        visible: list[OutdatedPackage] = []
        for item in items:
            if is_ignored(name, item.name, active_rules):
                ignored.append((name, item))
            else:
                visible.append(item)
        kept[name] = visible
    return kept, ignored


def describe_ignored(rows: Iterable[tuple[str, OutdatedPackage]]) -> str:
    """把被忽略的条目格式化成简短列表，供命令行提示使用。"""
    labels = [f"{manager}:{item.name}" for manager, item in rows]
    if not labels:
        return ""
    shown = "、".join(labels[:5])
    if len(labels) > 5:
        shown += f" 等 {len(labels)} 个"
    return shown
