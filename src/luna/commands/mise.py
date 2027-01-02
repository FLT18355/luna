"""mise 命令组：用 luna 操作 mise（状态、工具、任务、配置与升级）。"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Annotated, Any

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.commands._helpers import (
    EXTRA_ARGS_CONTEXT,
    add_command,
    auto_confirm,
)
from luna.commands.outdated import render_outdated
from luna.commands.search import render_search_results
from luna.config import load_config
from luna.errors import LunaError
from luna.ignore import split_ignored
from luna.managers._parsers import parse_mise_outdated_json, parse_mise_search
from luna.models import SearchResult
from luna.runner import Command, capture, execute, outdated_timeout, search_timeout
from luna.theme import console, info, warn

mise_app = typer.Typer(
    help="操作 mise：查看状态、管理工具、升级与运行任务。",
    no_args_is_help=False,
    invoke_without_command=True,
    rich_markup_mode="rich",
)

MISE_INSTALL_HINT = "可参考 https://mise.jdx.dev/getting-started.html 安装 mise。"


def _echo_json(payload: object) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def _require_mise() -> str:
    path = shutil.which("mise")
    if path is None:
        raise LunaError(f"未检测到 mise；{MISE_INSTALL_HINT}")
    return path


def _short_path(value: str) -> str:
    if not value:
        return ""
    home = str(Path.home())
    if value == home:
        return "~"
    if value.startswith(home + os.sep):
        return "~" + value[len(home) :]
    return value


def _error_text(completed: Any) -> str:
    text = (completed.stderr or completed.stdout or "").strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    useful = [
        line
        for line in lines
        if not line.startswith(("Run with MISE_", "mise ERROR Version:"))
    ]
    if not useful:
        return f"退出码 {completed.returncode}"
    cleaned = [
        line.removeprefix("mise ERROR ").removeprefix("error: ") for line in useful
    ]
    if len(cleaned) > 2:
        return "；".join(cleaned[:2])
    return "；".join(cleaned)


def _mise_command(args: list[str]) -> Command:
    return Command(["mise", *args])


def _run_mise(args: list[str], *, dry_run: bool, ask: bool = False) -> None:
    _require_mise()
    execute([_mise_command(args)], dry_run=dry_run, ask=ask)


# ---------------------------------------------------------------------------
# status


def _status_data() -> dict[str, Any]:
    _require_mise()
    completed = capture(["mise", "status", "--json"], timeout=15)
    if completed.returncode != 0:
        raise LunaError(f"无法读取 mise 状态：{_error_text(completed)}")
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise LunaError(f"mise status 返回了无法解析的 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise LunaError("mise status 返回的数据格式不正确。")
    return data


def _compact_names(items: list[str], *, limit: int = 5) -> str:
    if not items:
        return "（无）"
    shown = items[:limit]
    suffix = " …" if len(items) > limit else ""
    return "、".join(shown) + suffix


def _render_status(*, json_output: bool = False) -> None:
    path = _require_mise()
    data = _status_data()
    if json_output:
        _echo_json(data)
        return

    version = str(data.get("version") or "")
    cwd = str(data.get("cwd") or Path.cwd())
    config_files = data.get("config_files") if isinstance(data.get("config_files"), list) else []
    tools = data.get("tools") if isinstance(data.get("tools"), list) else []
    tasks = data.get("tasks") if isinstance(data.get("tasks"), list) else []
    env = data.get("env") if isinstance(data.get("env"), dict) else {}
    lockfiles = data.get("lockfiles") if isinstance(data.get("lockfiles"), list) else []

    tool_dicts = [item for item in tools if isinstance(item, dict)]
    installed_count = sum(1 for item in tool_dicts if item.get("installed"))
    missing_count = len(tool_dicts) - installed_count
    env_names = [str(name) for name in env.get("names", []) if str(name)]
    task_names: list[str] = []
    for task in tasks:
        if isinstance(task, dict):
            name = str(task.get("name") or "")
        else:
            name = str(task)
        if name:
            task_names.append(name)
    lock_names: list[str] = []
    for lock in lockfiles:
        if isinstance(lock, dict):
            value = str(lock.get("path") or lock.get("name") or "")
        else:
            value = str(lock)
        if value:
            lock_names.append(_short_path(value))

    console.print(
        f"[luna.brand]mise[/] [luna.version]{version or '未知版本'}[/] "
        f"[luna.desc]· {_short_path(cwd)}[/]"
    )

    summary = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    summary.add_column(style="luna.label", no_wrap=True)
    summary.add_column()
    summary.add_row("命令路径", Text(path, style="luna.accent"))
    summary.add_row("配置文件", Text(f"{len(config_files)} 个", style="luna.accent" if config_files else "luna.desc"))
    tools_text = Text(
        f"{len(tool_dicts)} 个（已安装 {installed_count}，未安装 {missing_count}）",
        style="luna.accent" if tool_dicts else "luna.desc",
    )
    summary.add_row("当前工具", tools_text)
    summary.add_row(
        "任务",
        Text(_compact_names(task_names), style="luna.accent" if task_names else "luna.desc"),
    )
    summary.add_row(
        "环境变量",
        Text(_compact_names(env_names), style="luna.accent" if env_names else "luna.desc"),
    )
    if lockfiles:
        summary.add_row("锁文件", Text(_compact_names(lock_names), style="luna.desc"))
    console.print(summary)

    if config_files:
        console.print("[luna.label]配置文件[/]")
        cfg_table = Table(
            box=box.SIMPLE_HEAD,
            show_header=True,
            header_style="luna.manager",
            padding=(0, 1),
            expand=False,
        )
        cfg_table.add_column("CONFIG FILE", no_wrap=True)
        cfg_table.add_column("SCOPE", no_wrap=True)
        cfg_table.add_column("STATUS", no_wrap=True)
        for entry in config_files:
            if not isinstance(entry, dict):
                continue
            cfg_path = _short_path(str(entry.get("path") or ""))
            scope = "全局" if entry.get("global") else "项目"
            if entry.get("untrusted"):
                status_text = Text("未信任（未加载）", style="luna.warn")
            elif entry.get("loaded"):
                status_text = Text("已加载", style="luna.ok")
            else:
                status_text = Text("未加载", style="luna.warn")
            cfg_table.add_row(
                Text(cfg_path, style="luna.accent"),
                Text(scope, style="luna.desc"),
                status_text,
            )
        console.print(cfg_table)

    if tool_dicts:
        console.print("[luna.label]当前配置的工具[/]")
        tool_table = Table(
            box=box.SIMPLE_HEAD,
            show_header=True,
            header_style="luna.manager",
            padding=(0, 1),
            expand=False,
        )
        tool_table.add_column("TOOL", no_wrap=True)
        tool_table.add_column("VERSION", no_wrap=True)
        tool_table.add_column("REQUEST", no_wrap=True)
        tool_table.add_column("SOURCE", overflow="ellipsis", max_width=42)
        tool_table.add_column("STATUS", no_wrap=True)
        for item in tool_dicts:
            installed = bool(item.get("installed"))
            status_text = Text("已安装", style="luna.ok") if installed else Text("未安装", style="luna.warn")
            tool_table.add_row(
                Text(str(item.get("name") or "-"), style="luna.pkg"),
                Text(str(item.get("version") or "-"), style="luna.version"),
                Text(str(item.get("request") or "-"), style="luna.desc"),
                Text(_short_path(str(item.get("source") or "")) or "-", style="luna.desc"),
                status_text,
            )
        console.print(tool_table)

    info(
        "常用：[luna.pkg]luna mise ls[/]、[luna.pkg]luna mise use <工具>[/]、"
        "[luna.pkg]luna mise upgrade[/]、[luna.pkg]luna mise run <任务>[/]。"
    )


@mise_app.callback(invoke_without_command=True)
def mise_root_callback(
    ctx: typer.Context,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="不带子命令时以 JSON 输出 mise status 的原始数据"),
    ] = False,
) -> None:
    """不带子命令时显示当前目录的 mise 状态摘要。"""
    if ctx.invoked_subcommand is None:
        _render_status(json_output=json_output)


@add_command(mise_app, "status", ())
def mise_status_cmd(
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出 mise status 的原始数据"),
    ] = False,
) -> None:
    """显示 mise 版本、配置文件、当前工具、任务和环境变量摘要（封装 mise status）。"""
    _render_status(json_output=json_output)


# ---------------------------------------------------------------------------
# list


@add_command(mise_app, "list", ("ls",))
def mise_list_cmd(
    tools: Annotated[
        list[str] | None,
        typer.Argument(help="只显示指定工具（如 node 或 node@24）"),
    ] = None,
    current: Annotated[
        bool,
        typer.Option("-c", "--current", help="只显示当前配置请求的版本"),
    ] = False,
    global_: Annotated[
        bool,
        typer.Option("-g", "--global", help="只显示全局配置请求的版本"),
    ] = False,
    installed_only: Annotated[
        bool,
        typer.Option("-i", "--installed", help="只显示已安装的版本"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出原始数据（等同 mise ls --json）"),
    ] = False,
) -> None:
    """列出 mise 已知的工具、版本和配置来源（封装 mise ls）。

    [dim]示例：[/dim]
    [luna.pkg]luna mise ls[/]
    [luna.pkg]luna mise ls --installed[/]
    [luna.pkg]luna mise ls --global node[/]
    [luna.pkg]luna mise ls --json[/]
    """
    _require_mise()
    args = ["ls", "--json"]
    if current:
        args.append("--current")
    if global_:
        args.append("--global")
    if installed_only:
        args.append("--installed")
    completed = capture(["mise", *args], timeout=15)
    if completed.returncode != 0:
        raise LunaError(f"mise ls 失败：{_error_text(completed)}")
    try:
        data = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise LunaError(f"mise ls 返回了无法解析的 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise LunaError("mise ls 返回的数据格式不正确。")

    # 带工具名调用 mise ls --json 会变成扁平数组并丢失工具名，因此这里始终读取
    # 完整对象后在 luna 内按工具名 / 版本前缀过滤。
    if tools:
        filtered: dict[str, Any] = {}
        for spec in tools:
            matches = [
                name
                for name in data
                if spec == name or spec.startswith(f"{name}@")
            ]
            if not matches:
                continue
            tool_name = max(matches, key=len)
            entries = data.get(tool_name)
            if not isinstance(entries, list):
                continue
            version_part = spec[len(tool_name) + 1 :] if spec != tool_name else ""
            selected: list[Any] = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                if version_part:
                    version = str(entry.get("version") or "")
                    requested = str(entry.get("requested_version") or "")
                    if not (version.startswith(version_part) or requested == version_part):
                        continue
                selected.append(entry)
            bucket = filtered.setdefault(tool_name, [])
            for entry in selected:
                if entry not in bucket:
                    bucket.append(entry)
        data = filtered

    if json_output:
        _echo_json(data)
        return

    rows: list[tuple[str, dict[str, Any]]] = []
    for tool_name in sorted(data):
        entries = data[tool_name]
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict):
                rows.append((tool_name, entry))

    if not rows:
        info("没有匹配的 mise 工具。")
        return

    table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="luna.manager",
        padding=(0, 1),
        expand=False,
    )
    table.add_column("TOOL", no_wrap=True)
    table.add_column("VERSION", no_wrap=True)
    table.add_column("REQUESTED", no_wrap=True)
    table.add_column("STATUS", no_wrap=True)
    table.add_column("SOURCE", overflow="ellipsis", max_width=46)
    for tool_name, entry in rows:
        version = str(entry.get("version") or "-")
        requested = str(entry.get("requested_version") or "-")
        installed = bool(entry.get("installed"))
        active = bool(entry.get("active"))
        if not installed:
            status_text = Text("未安装", style="luna.warn")
        elif active:
            status_text = Text("active", style="luna.ok")
        else:
            status_text = Text("已安装", style="luna.info")
        source = entry.get("source")
        source_path = ""
        if isinstance(source, dict):
            source_path = str(source.get("path") or "")
        elif isinstance(source, str):
            source_path = source
        table.add_row(
            Text(tool_name, style="luna.pkg"),
            Text(version, style="luna.version"),
            Text(requested, style="luna.desc"),
            status_text,
            Text(_short_path(source_path) or "-", style="luna.desc"),
        )
    console.print(f"[luna.brand]mise[/] [luna.desc]工具版本 · {len({name for name, _ in rows})} 个工具 / {len(rows)} 条记录[/]")
    console.print(table)


# ---------------------------------------------------------------------------
# search


@add_command(mise_app, "search", ("s", "find"))
def mise_search_cmd(
    query: Annotated[
        list[str] | None,
        typer.Argument(help="要搜索的工具名或关键词"),
    ] = None,
    limit: Annotated[
        int | None,
        typer.Option("-n", "--limit", help="最多显示多少条结果，0 表示不限制"),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 数组输出结果"),
    ] = False,
) -> None:
    """搜索 mise 可安装的工具（封装 mise search）。

    [dim]示例：[/dim]
    [luna.pkg]luna mise search node[/]
    [luna.pkg]luna mise search ripgrep --limit 10[/]
    [luna.pkg]luna mise search node --json[/]
    """
    if not query:
        raise LunaError("请输入搜索关键词，例如：luna mise search node。")
    query_text = " ".join(query)
    _require_mise()
    try:
        completed = capture(
            ["mise", "search", query_text],
            timeout=search_timeout(),
            raise_on_timeout=True,
        )
    except LunaError as exc:
        raise LunaError(f"mise 搜索失败：{exc}") from exc
    if completed.returncode != 0:
        raise LunaError(f"mise 搜索失败：{_error_text(completed)}")
    results: list[SearchResult] = parse_mise_search(completed.stdout)
    effective_limit = load_config().search_limit if limit is None else limit
    if effective_limit < 0:
        raise LunaError("--limit 不能是负数。")
    if json_output:
        shown = results if effective_limit == 0 else results[:effective_limit]
        _echo_json([item.to_dict() for item in shown])
        return
    if not results:
        info(f"没有找到与 [luna.pkg]{query_text}[/] 匹配的 mise 工具。")
        return
    console.print(
        f"[luna.desc]在[/] [luna.brand]mise[/] [luna.desc]中搜索[/] "
        f"[luna.pkg]{query_text}[/][luna.desc]：共 {len(results)} 条结果[/]"
    )
    render_search_results(
        [("mise", item) for item in results],
        show_manager=False,
        limit=effective_limit,
    )


# ---------------------------------------------------------------------------
# install / use / unuse / uninstall / upgrade / outdated


@add_command(mise_app, "install", ("i",))
def mise_install_cmd(
    tools: Annotated[
        list[str] | None,
        typer.Argument(help="要安装的工具，如 node@24；不填则安装当前配置里的全部工具"),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("-f", "--force", help="即使已安装也重新安装"),
    ] = False,
    locked: Annotated[
        bool,
        typer.Option("--locked", help="要求使用锁文件里预解析的下载地址"),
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
    """安装当前配置里的工具，或安装指定的工具版本（封装 mise install）。

    与 `luna mise use` 的区别：`install` 不修改 mise 配置文件。

    [dim]示例：[/dim]
    [luna.pkg]luna mise install[/] — 安装当前配置里的全部工具
    [luna.pkg]luna mise install node@24[/] — 临时安装指定版本
    [luna.pkg]luna mise install --force[/] — 强制重装配置里的工具
    """
    confirmed = auto_confirm(yes)
    args = ["install"]
    if force:
        args.append("--force")
    if locked:
        args.append("--locked")
    if confirmed:
        args.append("-y")
    args.extend(tools or [])
    _run_mise(args, dry_run=dry_run, ask=not confirmed)


@add_command(mise_app, "use", ("add",))
def mise_use_cmd(
    tools: Annotated[
        list[str],
        typer.Argument(help="要安装并写入配置的工具，如 node@24 或 cargo:ripgrep@latest"),
    ],
    global_: Annotated[
        bool,
        typer.Option("-g", "--global", help="写入全局配置（默认写入当前项目配置）"),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("-f", "--force", help="即使已安装也重新安装"),
    ] = False,
    env_name: Annotated[
        str | None,
        typer.Option("-e", "--env", help="写入当前目录的 mise.<ENV>.toml"),
    ] = None,
    path: Annotated[
        str | None,
        typer.Option("-p", "--path", help="写入指定的配置文件或目录"),
    ] = None,
    pin: Annotated[
        bool,
        typer.Option("--pin", help="写入解析后的精确版本号，而不是版本请求"),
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
    """安装工具并写入 mise 配置（封装 mise use）。

    默认写入当前项目的配置；使用 `-g/--global` 写入全局配置。
    在项目外运行时可能创建项目配置文件，请按需指定 `-g`。

    [dim]示例：[/dim]
    [luna.pkg]luna mise use node@24[/] — 当前项目使用 Node 24
    [luna.pkg]luna mise use -g node@24[/] — 全局使用 Node 24
    [luna.pkg]luna mise use -g cargo:ripgrep@latest[/] — 通过 cargo 后端安装 ripgrep
    [luna.pkg]luna mise use --env local node@24[/] — 写入 mise.local.toml
    """
    if not tools:
        raise LunaError("请至少指定一个要使用的工具，例如：luna mise use -g node@24。")
    confirmed = auto_confirm(yes)
    args = ["use"]
    if global_:
        args.append("-g")
    if force:
        args.append("-f")
    if env_name:
        args.extend(["--env", env_name])
    if path:
        args.extend(["--path", path])
    if pin:
        args.append("--pin")
    if confirmed:
        args.append("-y")
    args.extend(tools)
    _run_mise(args, dry_run=dry_run, ask=not confirmed)


@add_command(mise_app, "unuse", ())
def mise_unuse_cmd(
    tools: Annotated[
        list[str],
        typer.Argument(help="要从配置中移除的工具，如 node 或 node@24"),
    ],
    global_: Annotated[
        bool,
        typer.Option("-g", "--global", help="编辑全局配置"),
    ] = False,
    env_name: Annotated[
        str | None,
        typer.Option("-e", "--env", help="编辑当前目录的 mise.<ENV>.toml"),
    ] = None,
    path: Annotated[
        str | None,
        typer.Option("-p", "--path", help="编辑指定的配置文件或目录"),
    ] = None,
    no_prune: Annotated[
        bool,
        typer.Option("--no-prune", help="只移除配置请求，不清理未使用的安装"),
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
    """从 mise 配置中移除工具请求，并清理不再使用的安装（封装 mise unuse）。

    只移除安装、不改配置请使用 `luna mise uninstall`。

    [dim]示例：[/dim]
    [luna.pkg]luna mise unuse node[/]
    [luna.pkg]luna mise unuse -g node@24[/]
    [luna.pkg]luna mise unuse --no-prune node[/]
    """
    if not tools:
        raise LunaError("请至少指定一个要移除的工具，例如：luna mise unuse node。")
    confirmed = auto_confirm(yes)
    args = ["unuse"]
    if global_:
        args.append("-g")
    if env_name:
        args.extend(["--env", env_name])
    if path:
        args.extend(["--path", path])
    if no_prune:
        args.append("--no-prune")
    if confirmed:
        args.append("-y")
    args.extend(tools)
    _run_mise(args, dry_run=dry_run, ask=not confirmed)


@add_command(mise_app, "uninstall", ("rm", "remove"))
def mise_uninstall_cmd(
    tools: Annotated[
        list[str] | None,
        typer.Argument(help="要卸载的工具版本，如 node@24.5.0；不填时需配合 --all 或 --project"),
    ] = None,
    all_flag: Annotated[
        bool,
        typer.Option("-a", "--all", help="移除指定工具的全部版本；不带工具名时移除全部工具"),
    ] = False,
    project: Annotated[
        bool,
        typer.Option("--project", help="移除当前项目配置请求的已安装版本"),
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
    """移除 mise 的已安装版本，但保留配置文件里的请求（封装 mise uninstall）。

    [dim]示例：[/dim]
    [luna.pkg]luna mise uninstall node@24.5.0[/]
    [luna.pkg]luna mise uninstall --all node[/]
    [luna.pkg]luna mise uninstall --project --yes[/]
    """
    if not tools and not all_flag and not project:
        raise LunaError("请指定要卸载的工具，或使用 --all / --project。")
    confirmed = auto_confirm(yes)
    args = ["uninstall"]
    if all_flag:
        args.append("--all")
    if project:
        args.append("--project")
    if confirmed:
        args.append("-y")
    args.extend(tools or [])
    _run_mise(args, dry_run=dry_run, ask=not confirmed)


@add_command(mise_app, "upgrade", ("up",))
def mise_upgrade_cmd(
    tools: Annotated[
        list[str] | None,
        typer.Argument(help="只升级指定工具，如 node 或 node@20；不填则升级当前配置里的工具"),
    ] = None,
    global_: Annotated[
        bool,
        typer.Option("-g", "--global", help="只升级全局配置里的工具"),
    ] = False,
    bump: Annotated[
        bool,
        typer.Option("-b", "--bump", help="升级到最新版本并更新配置请求"),
    ] = False,
    pin: Annotated[
        bool,
        typer.Option("--pin", help="配合 --bump 写入解析后的精确版本号"),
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
    """升级 mise 工具（封装 mise upgrade）。

    [dim]示例：[/dim]
    [luna.pkg]luna mise upgrade[/]
    [luna.pkg]luna mise upgrade -g node[/]
    [luna.pkg]luna mise upgrade --bump[/]
    [luna.pkg]luna mise upgrade --dry-run[/]
    """
    confirmed = auto_confirm(yes)
    args = ["upgrade"]
    if global_:
        args.append("--global")
    if bump:
        args.append("--bump")
    if pin:
        args.append("--pin")
    if confirmed:
        args.append("-y")
    args.extend(tools or [])
    _run_mise(args, dry_run=dry_run, ask=not confirmed)


@add_command(mise_app, "outdated", ("out",))
def mise_outdated_cmd(
    tools: Annotated[
        list[str] | None,
        typer.Argument(help="只检查指定工具，如 node@20；不填则检查当前配置里的工具"),
    ] = None,
    bump: Annotated[
        bool,
        typer.Option("-b", "--bump", help="与最新版本比较，而不只看配置请求范围"),
    ] = False,
    inactive: Annotated[
        bool,
        typer.Option("--inactive", help="同时检查当前配置未请求的已安装工具"),
    ] = False,
    global_: Annotated[
        bool,
        typer.Option("-g", "--global", help="只检查全局配置里的工具"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 数组输出可升级的工具"),
    ] = False,
) -> None:
    """检查 mise 可升级的工具（封装 mise outdated --json）。

    [dim]示例：[/dim]
    [luna.pkg]luna mise outdated[/]
    [luna.pkg]luna mise outdated --bump[/]
    [luna.pkg]luna mise outdated --global --json[/]
    """
    _require_mise()
    args = ["outdated", "--json"]
    if bump:
        args.append("--bump")
    if inactive:
        args.append("--inactive")
    if global_:
        args.append("--global")
    args.extend(tools or [])
    completed = capture(
        ["mise", *args],
        timeout=outdated_timeout(),
        raise_on_timeout=True,
    )
    if completed.returncode != 0:
        raise LunaError(f"mise outdated 失败：{_error_text(completed)}")
    packages = parse_mise_outdated_json(completed.stdout)
    rules = list(load_config().outdated_ignore)
    filtered, ignored = split_ignored({"mise": packages}, rules)
    rows = [item for item in filtered.get("mise", [])]
    if json_output:
        _echo_json([item.to_dict() for item in rows])
        return
    render_outdated(
        [("mise", item) for item in rows],
        show_manager=False,
        ignored=ignored,
    )


# ---------------------------------------------------------------------------
# run


@add_command(mise_app, "run", ("r",), context_settings=EXTRA_ARGS_CONTEXT)
def mise_run_cmd(
    ctx: typer.Context,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将要执行的命令，不实际运行"),
    ] = False,
) -> None:
    """运行当前项目的 mise 任务（封装 mise run）。

    任务名及其参数会原样传给 mise run；mise 的任务选项也可以透传。
    需要在任务名前加 `--` 来避免与 luna 的选项混淆。

    [dim]示例：[/dim]
    [luna.pkg]luna mise run build[/]
    [luna.pkg]luna mise run test -- -q[/]
    [luna.pkg]luna mise run --force build[/]
    [luna.pkg]luna mise run build --dry-run[/]
    """
    _require_mise()
    args = list(ctx.args)
    if args and args[0] == "--":
        args = args[1:]
    if not args:
        raise LunaError("请指定要运行的任务，例如：luna mise run build。")
    execute([Command(["mise", "run", *args])], dry_run=dry_run)


def register(app: typer.Typer) -> None:
    """保留与其它命令模块一致的注册接口（mise 是独立命令组）。"""
    app.add_typer(mise_app, name="mise")
