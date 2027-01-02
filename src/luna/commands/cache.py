"""cache 命令组。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.cache import (
    CACHE_SECTIONS,
    OUTDATED,
    PROBE,
    SEARCH,
    SECTION_ALIASES,
    SECTION_LABELS,
    VERSIONS,
    CacheEntry,
    CacheSectionUsage,
    cache_section_path,
    cache_section_usages,
    cache_stats,
    clear_cache_sections,
    human_size,
    list_entries,
    prune_cache,
)
from luna.catalog import MANAGER_NAME_TO_MODULE
from luna.commands._helpers import (
    add_command,
    auto_confirm,
    complete_cache_path_section,
    complete_cache_section,
    complete_manager,
    ready_manager,
)
from luna.config import load_config
from luna.daemon import DaemonStatus
from luna.daemon import status as daemon_status
from luna.errors import LunaError
from luna.paths import cache_dir
from luna.probe import available_map, outdated_info, versions_info
from luna.registry import all_managers, get_manager
from luna.runner import execute
from luna.theme import console, info, success

cache_app = typer.Typer(
    help=(
        "管理 luna 自身的分类缓存（搜索 / 探测 / 版本 / 更新检查），"
        "以及所有包管理器各自的缓存。"
    ),
    no_args_is_help=False,
    invoke_without_command=True,
    rich_markup_mode="rich",
)


def _echo_json(payload: object) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def _format_age(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} 秒前"
    if seconds < 3600:
        return f"{seconds // 60} 分钟前"
    if seconds < 86400:
        return f"{seconds // 3600} 小时前"
    return f"{seconds // 86400} 天前"


@dataclass
class _Overview:
    cache_path: Path
    count: int
    total: int
    ttl: int
    entries: list[CacheEntry]
    usages: dict[str, CacheSectionUsage]
    version_count: int
    version_checked: float | None
    outdated_managers: int
    outdated_count: int
    outdated_checked: float | None
    daemon: DaemonStatus
    cache_managers: list[type]
    available_cache_names: list[str]
    unsupported_available: list[str]

    @property
    def expired_entries(self) -> int:
        return sum(1 for entry in self.entries if entry.expired)

    def to_dict(self) -> dict[str, object]:
        search = self.usages[SEARCH]
        probe = self.usages[PROBE]
        versions = self.usages[VERSIONS]
        outdated = self.usages[OUTDATED]
        return {
            "cacheDir": str(self.cache_path),
            "total": {"files": self.count, "bytes": self.total},
            "searchCacheTtl": self.ttl,
            "sections": {
                "search": {
                    **search.to_dict(),
                    "entries": len(self.entries),
                    "expired": self.expired_entries,
                },
                "probe": probe.to_dict(),
                "versions": {
                    **versions.to_dict(),
                    "entries": self.version_count,
                    "checked": self.version_checked,
                },
                "outdated": {
                    **outdated.to_dict(),
                    "managers": self.outdated_managers,
                    "packages": self.outdated_count,
                    "checked": self.outdated_checked,
                },
            },
            "daemon": {
                "running": self.daemon.running,
                "pid": self.daemon.pid,
            },
            "packageManagers": {
                "supported": len(self.cache_managers),
                "available": self.available_cache_names,
                "unsupported": self.unsupported_available,
            },
        }


def _collect_overview() -> _Overview:
    config = load_config()
    ttl = config.search_cache_ttl
    entries = list_entries(ttl=ttl)
    available = available_map()
    usages = {usage.name: usage for usage in cache_section_usages()}
    count, total = cache_stats()
    version_count, version_checked = versions_info()
    outdated_managers, outdated_count, outdated_checked = outdated_info()
    daemon = daemon_status()
    managers = all_managers()
    cache_managers = [cls for cls in managers if cls.supports("cache_clean")]
    available_cache_names = [
        cls.name for cls in cache_managers if available.get(cls.name)
    ]
    unsupported_available = [
        cls.name
        for cls in managers
        if available.get(cls.name) and not cls.supports("cache_clean")
    ]
    return _Overview(
        cache_path=cache_dir(),
        count=count,
        total=total,
        ttl=ttl,
        entries=entries,
        usages=usages,
        version_count=version_count,
        version_checked=version_checked,
        outdated_managers=outdated_managers,
        outdated_count=outdated_count,
        outdated_checked=outdated_checked,
        daemon=daemon,
        cache_managers=cache_managers,
        available_cache_names=available_cache_names,
        unsupported_available=unsupported_available,
    )


def render_overview(*, json_output: bool = False) -> None:
    data = _collect_overview()
    if json_output:
        _echo_json(data.to_dict())
        return

    now = time.time()
    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column(style="luna.label", no_wrap=True)
    table.add_column()
    table.add_row("缓存目录", Text(str(data.cache_path), style="luna.accent"))
    table.add_row(
        "缓存占用",
        Text(f"{data.count} 个文件，共 {human_size(data.total)}", style="luna.desc"),
    )
    table.add_row(
        "搜索缓存有效期",
        Text(
            f"{data.ttl} 秒" if data.ttl > 0 else "已禁用（缓存读写已关闭）",
            style="luna.desc",
        ),
    )
    if data.daemon.running and data.daemon.pid is not None:
        daemon_text = Text("运行中", style="luna.ok")
        daemon_text.append(f"（PID {data.daemon.pid}）", style="luna.desc")
    else:
        daemon_text = Text("未运行（可选：luna daemon start）", style="luna.desc")
    table.add_row("后台刷新", daemon_text)

    console.print("[luna.brand]luna 缓存[/]")
    console.print(table)

    section_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    section_table.add_column(style="luna.label", no_wrap=True)
    section_table.add_column()

    search_usage = data.usages[SEARCH]
    search_text = Text(
        f"{len(data.entries)} 个条目，{human_size(search_usage.bytes)}",
        style="luna.pink" if data.entries else "luna.desc",
    )
    if data.expired_entries:
        search_text.append(f"（已过期 {data.expired_entries} 个）", style="luna.warn")
    if data.ttl <= 0 and data.entries:
        search_text.append("（缓存已禁用，可清理）", style="luna.warn")
    section_table.add_row("搜索缓存", search_text)

    probe_usage = data.usages[PROBE]
    if probe_usage.files:
        probe_text = Text(
            f"probe.json，{human_size(probe_usage.bytes)}（约 2 分钟有效）",
            style="luna.desc",
        )
    else:
        probe_text = Text("暂无", style="luna.desc")
    section_table.add_row("探测缓存", probe_text)

    version_usage = data.usages[VERSIONS]
    if version_usage.files or data.version_count:
        version_text = Text(
            f"{data.version_count} 个管理器，{human_size(version_usage.bytes)}",
            style="luna.desc",
        )
        if data.version_checked is not None:
            age = max(0, int(now - data.version_checked))
            version_text.append(f"，{_format_age(age)}更新", style="luna.desc")
    else:
        version_text = Text("暂无（首次探测管理器版本时创建）", style="luna.desc")
    section_table.add_row("版本缓存", version_text)

    outdated_usage = data.usages[OUTDATED]
    if data.outdated_checked is not None:
        age = max(0, int(now - data.outdated_checked))
        outdated_text = Text(
            f"{data.outdated_managers} 个管理器共 {data.outdated_count} 个可升级包，"
            f"{human_size(outdated_usage.bytes)}，{_format_age(age)}更新",
            style="luna.desc",
        )
    else:
        outdated_text = Text("暂无（运行 luna outdated 后创建）", style="luna.desc")
    section_table.add_row("更新检查缓存", outdated_text)

    console.print()
    console.print("[luna.brand]缓存分类[/]")
    console.print(section_table)
    if data.expired_entries:
        info(
            f"发现 {data.expired_entries} 个已过期的搜索缓存条目，"
            "可用 [luna.pkg]luna cache prune[/] 清理。"
        )

    manager_table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    manager_table.add_column(style="luna.label", no_wrap=True)
    manager_table.add_column()
    manager_table.add_row(
        "支持清理",
        Text(
            f"{len(data.cache_managers)} 个内置管理器支持，"
            f"当前可用 {len(data.available_cache_names)} 个",
            style="luna.desc",
        ),
    )
    manager_table.add_row(
        "可清理管理器",
        Text(
            ", ".join(data.available_cache_names) or "（无）",
            style="luna.accent" if data.available_cache_names else "luna.desc",
        ),
    )
    if data.unsupported_available:
        manager_table.add_row(
            "无内置清理",
            Text(
                f"{', '.join(data.unsupported_available)}（这些包管理器没有可用的内置缓存清理命令）",
                style="luna.desc",
            ),
        )
    manager_table.add_row(
        "清理方式",
        Text(
            "luna cache purge 清理全部可用管理器；也可指定：luna cache purge pacman uv",
            style="luna.desc",
        ),
    )

    console.print()
    console.print("[luna.brand]包管理器缓存[/]")
    console.print(manager_table)
    info(
        "使用 [luna.pkg]luna cache list[/] 查看搜索缓存，"
        "[luna.pkg]luna cache prune[/] 清理过期缓存，"
        "[luna.pkg]luna cache clear[/] 清空 luna 缓存，"
        "[luna.pkg]luna cache purge[/] 清理包管理器缓存。"
    )


@cache_app.callback(invoke_without_command=True)
def cache_root(
    ctx: typer.Context,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出缓存概况（不带子命令时）"),
    ] = False,
) -> None:
    """不带子命令时显示缓存概况。"""
    if ctx.invoked_subcommand is None:
        render_overview(json_output=json_output)


@add_command(cache_app, "list", ("ls",))
def cache_list_cmd(
    manager: Annotated[
        str | None,
        typer.Option("-m", "--manager", autocompletion=complete_manager, help="只显示指定管理器的搜索缓存条目"),
    ] = None,
    expired: Annotated[
        bool,
        typer.Option("--expired", help="只显示已经过期的搜索缓存条目"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出缓存条目"),
    ] = False,
) -> None:
    """列出 luna 的搜索缓存条目。"""
    ttl = load_config().search_cache_ttl
    entries = list_entries(ttl=ttl)
    if manager:
        wanted = manager.strip().lower()
        entries = [entry for entry in entries if entry.manager.lower() == wanted]
    if expired:
        entries = [entry for entry in entries if entry.expired]
    entries.sort(key=lambda entry: entry.created, reverse=True)

    if json_output:
        _echo_json(
            [
                {
                    "manager": entry.manager,
                    "query": entry.query,
                    "results": entry.results,
                    "created": int(entry.created),
                    "age": entry.age,
                    "size": entry.size,
                    "expired": entry.expired,
                    "path": str(entry.path),
                }
                for entry in entries
            ]
        )
        return

    if not entries:
        if manager or expired:
            info("没有符合条件的搜索缓存条目。")
        else:
            info("搜索缓存为空，运行 luna search 后会自动生成。")
        return

    table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="luna.manager",
        padding=(0, 1),
        expand=False,
    )
    table.add_column("MANAGER", no_wrap=True)
    table.add_column("QUERY", no_wrap=True)
    table.add_column("RESULTS", justify="right", no_wrap=True)
    table.add_column("AGE", no_wrap=True)
    table.add_column("SIZE", justify="right", no_wrap=True)
    table.add_column("STATUS", no_wrap=True)

    for entry in entries:
        if entry.expired:
            status = Text("已过期", style="luna.warn")
        else:
            status = Text("有效", style="luna.ok")
        table.add_row(
            Text(entry.manager, style="luna.manager"),
            Text(entry.query, style="luna.pkg"),
            str(entry.results),
            Text(_format_age(entry.age), style="luna.desc"),
            Text(human_size(entry.size), style="luna.desc"),
            status,
        )
    console.print(table)


def _parse_sections(values: list[str]) -> list[str]:
    tokens: list[str] = []
    for value in values:
        for part in value.replace(",", " ").split():
            tokens.append(part.strip().lower())
    if not tokens:
        return list(CACHE_SECTIONS)
    if any(token in {"all", "*"} for token in tokens):
        if len(tokens) > 1:
            raise LunaError("all 不能和其他缓存类型同时使用。")
        return list(CACHE_SECTIONS)

    selected: list[str] = []
    for token in tokens:
        section = SECTION_ALIASES.get(token)
        if section is None:
            choices = "、".join(CACHE_SECTIONS)
            raise LunaError(f"未知的缓存类型：{token}（可选：{choices}、all）")
        if section not in selected:
            selected.append(section)
    return selected


@add_command(cache_app, "clear", ("clean", "rm"))
def cache_clear_cmd(
    sections: Annotated[
        list[str] | None,
        typer.Argument(
            help="要清理的缓存类型：search / probe / versions / outdated / all；不填则全部清理",
            autocompletion=complete_cache_section,
        ),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将清理的内容，不修改文件"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出清理结果"),
    ] = False,
) -> None:
    """清空 luna 自己的缓存，也可以只清理指定分类。

    缓存分类：search（搜索）、probe（可用性探测）、versions（版本）、
    outdated（更新检查）。默认清理全部。

    [dim]示例：[/dim]
    [luna.pkg]luna cache clear[/] — 清空全部 luna 缓存
    [luna.pkg]luna cache clear search[/] — 只清理搜索缓存
    [luna.pkg]luna cache clear search outdated --dry-run[/]
    """
    targets = _parse_sections(sections or [])
    results = clear_cache_sections(targets, dry_run=dry_run)
    total_files = sum(result.files for result in results)
    total_bytes = sum(result.bytes for result in results)

    if json_output:
        _echo_json(
            {
                "dryRun": dry_run,
                "sections": [result.to_dict() for result in results],
                "totalFiles": total_files,
                "totalBytes": total_bytes,
            }
        )
        return

    if total_files == 0:
        info("所选缓存已经是空的。")
        return
    for result in results:
        if result.files == 0:
            continue
        verb = "将清除" if dry_run else "清除"
        info(
            f"{SECTION_LABELS[result.section]}：{verb} {result.files} 个文件，"
            f"释放 {human_size(result.bytes)}"
        )
    if dry_run:
        info("dry-run 模式，没有修改任何文件。")
    else:
        success(f"已清除 {total_files} 个缓存文件，释放 {human_size(total_bytes)}。")


@add_command(cache_app, "prune", ())
def cache_prune_cmd(
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将清理的内容，不修改文件"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出清理结果"),
    ] = False,
) -> None:
    """清理过期的搜索 / 探测 / 版本缓存，以及损坏和临时文件。

    有效的 outdated.json 会被保留，供 luna outdated --cached 使用；
    搜索缓存是否过期由配置 search_cache_ttl 决定。

    [dim]示例：[/dim]
    [luna.pkg]luna cache prune[/]
    [luna.pkg]luna cache prune --dry-run[/]
    [luna.pkg]luna cache prune --json[/]
    """
    ttl = load_config().search_cache_ttl
    report = prune_cache(ttl, dry_run=dry_run)
    if json_output:
        payload = report.to_dict()
        payload["dryRun"] = dry_run
        payload["freed"] = human_size(report.freed_bytes)
        _echo_json(payload)
        return

    if not report.changed:
        info("缓存很干净，没有可清理的过期条目。")
        return

    lines: list[str] = []
    if report.expired_search:
        lines.append(f"搜索缓存：过期 {report.expired_search} 个条目")
    if report.corrupt_search:
        lines.append(f"搜索缓存：损坏 {report.corrupt_search} 个文件")
    if report.temp_search:
        lines.append(f"搜索缓存：临时文件 {report.temp_search} 个")
    if report.expired_probe:
        lines.append(f"探测缓存：过期 {report.expired_probe} 个文件")
    if report.expired_versions:
        lines.append(f"版本缓存：过期 {report.expired_versions} 个条目")
    if report.corrupt_aux:
        lines.append(f"其他缓存：损坏 {report.corrupt_aux} 个文件")
    for line in lines:
        info(line)

    if dry_run:
        info(
            f"dry-run 模式：预计释放 {human_size(report.freed_bytes)}，没有修改任何文件。"
        )
    else:
        success(f"已清理过期缓存，释放 {human_size(report.freed_bytes)}。")


@add_command(cache_app, "path", ())
def cache_path_cmd(
    section: Annotated[
        str | None,
        typer.Argument(
            help="缓存类型：search / probe / versions / outdated；不填输出缓存根目录",
            autocompletion=complete_cache_path_section,
        ),
    ] = None,
) -> None:
    """显示 luna 缓存根目录或指定缓存文件的路径（适合脚本使用）。"""
    try:
        target = cache_section_path(section)
    except ValueError as exc:
        raise LunaError(str(exc)) from exc
    typer.echo(str(target))


@add_command(cache_app, "purge", ())
def cache_purge_cmd(
    managers: Annotated[
        list[str] | None,
        typer.Argument(
            help="要清理缓存的包管理器；不填则清理所有可用且支持清理缓存的管理器",
            autocompletion=complete_manager,
        ),
    ] = None,
    all_flag: Annotated[
        bool,
        typer.Option("--all", help="清理所有可用且支持清理缓存的包管理器"),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option("-y", "--yes", help="自动确认，不进行交互询问"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将要执行的命令，不实际运行"),
    ] = False,
) -> None:
    """调用各个包管理器自己的缓存清理命令（如 pacman -Sc、uv cache clean）。

    不指定管理器或使用 --all 时，会清理所有当前可用且支持清理缓存的包管理器。

    [dim]示例：[/dim]
    [luna.pkg]luna cache purge[/] — 清理所有可用包管理器的缓存
    [luna.pkg]luna cache purge --all --dry-run[/] — 预览全部清理命令
    [luna.pkg]luna cache purge pacman uv[/] — 只清理 pacman 和 uv
    """
    managers = managers or []
    if managers and all_flag:
        raise LunaError("--all 不能和指定的管理器同时使用。")

    targets = []
    if managers:
        seen: set[str] = set()
        for name in managers:
            mgr = ready_manager(name)
            if not mgr.supports("cache_clean"):
                supported = [m.name for m in all_managers() if m.supports("cache_clean")]
                raise LunaError(f"{mgr.name} 不支持清理缓存（支持：{', '.join(supported)}）")
            if mgr.name not in seen:
                seen.add(mgr.name)
                targets.append(mgr)
    else:
        from luna.probe import scan_available

        available = scan_available()
        for name in MANAGER_NAME_TO_MODULE:
            if not available.get(name):
                continue
            cls = get_manager(name)
            if cls is None or not cls.supports("cache_clean"):
                continue
            targets.append(cls())
        if not targets:
            info("没有可用的支持清理缓存的包管理器，运行 luna managers 查看可用管理器。")
            return

    pending = []
    for mgr in targets:
        pending.extend(mgr.cache_clean())
    if not pending:
        info("没有可清理的缓存命令。")
        return

    info(f"目标管理器：{'、'.join(mgr.name for mgr in targets)}")
    yes = auto_confirm(yes)
    execute(pending, dry_run=dry_run, ask=not yes, continue_on_error=True)
