"""daemon 命令组：管理后台缓存刷新守护进程。"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.commands._helpers import add_command
from luna.daemon import (
    DEFAULT_INTERVAL,
    MIN_INTERVAL,
    log_file,
    refresh_now,
    state_file,
    status as daemon_status,
    start as start_daemon,
    stop as stop_daemon,
)
from luna.errors import LunaError
from luna.theme import console, info, success

daemon_app = typer.Typer(
    help="管理后台缓存刷新守护进程（可选）。",
    no_args_is_help=False,
    invoke_without_command=True,
    rich_markup_mode="rich",
)


def _format_timestamp(value: object) -> str:
    if not isinstance(value, (int, float)):
        return "-"
    return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M:%S")


def _summary_text(meta: dict[str, object]) -> str:
    error = meta.get("last_error")
    if isinstance(error, str) and error:
        return f"失败：{error}"
    summary = meta.get("last_summary")
    if not isinstance(summary, dict):
        return "-"
    text = (
        f"可用 {summary.get('available', 0)} 个管理器，"
        f"版本 {summary.get('versions', 0)} 个，"
        f"可升级 {summary.get('outdated_packages', 0)} 个"
    )
    skipped = summary.get("outdated_skipped")
    if isinstance(skipped, list) and skipped:
        text += f"（跳过 {'、'.join(str(name) for name in skipped)}）"
    return text


def render_status() -> None:
    current = daemon_status()
    meta = current.meta or {}

    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column(style="luna.label", no_wrap=True)
    table.add_column()

    if current.running:
        status_text = Text("运行中", style="luna.ok")
        status_text.append(f"（PID {current.pid}）", style="luna.desc")
    else:
        status_text = Text("未运行", style="luna.desc")
    table.add_row("状态", status_text)

    interval = meta.get("interval")
    if isinstance(interval, int):
        table.add_row("刷新间隔", Text(f"{interval} 秒", style="luna.desc"))
    if current.running:
        table.add_row("启动时间", Text(_format_timestamp(meta.get("started")), style="luna.desc"))
        if meta.get("last_refresh") is None:
            table.add_row("上次刷新", Text("首次刷新进行中...", style="luna.warn"))
            table.add_row("最近结果", Text("正在后台探测可用管理器、版本和更新", style="luna.desc"))
        else:
            table.add_row("上次刷新", Text(_format_timestamp(meta.get("last_refresh")), style="luna.desc"))
            table.add_row("最近结果", Text(_summary_text(meta), style="luna.desc"))
            last_refresh = meta.get("last_refresh")
            if isinstance(last_refresh, (int, float)) and isinstance(interval, int) and interval > 0:
                next_refresh = last_refresh + interval
                if next_refresh <= time.time():
                    table.add_row("下次刷新", Text("即将刷新", style="luna.warn"))
                else:
                    table.add_row("下次刷新", Text(_format_timestamp(next_refresh), style="luna.desc"))
    state_text = Text(str(state_file()), style="luna.accent")
    if not state_file().exists():
        state_text.append("（当前不存在）", style="luna.desc")
    table.add_row("状态文件", state_text)
    log_text = Text(str(log_file()), style="luna.accent")
    if not log_file().exists():
        log_text.append("（当前不存在）", style="luna.desc")
    table.add_row("日志文件", log_text)

    console.print("[luna.brand]luna 守护进程[/]")
    console.print(table)
    if not current.running:
        info(
            "守护进程是可选的：运行 [luna.pkg]luna daemon start[/] 可在后台定期刷新版本与更新检查缓存。"
        )


@daemon_app.callback(invoke_without_command=True)
def daemon_root(ctx: typer.Context) -> None:
    """不带子命令时显示守护进程状态。"""
    if ctx.invoked_subcommand is None:
        render_status()


@add_command(daemon_app, "start", ())
def daemon_start_cmd(
    interval: Annotated[
        int,
        typer.Option("-i", "--interval", help=f"后台刷新间隔（秒），最小 {MIN_INTERVAL}"),
    ] = DEFAULT_INTERVAL,
) -> None:
    """启动后台守护进程，定期刷新缓存。"""
    if interval < MIN_INTERVAL:
        raise LunaError(f"刷新间隔不能小于 {MIN_INTERVAL} 秒。")
    started, pid = start_daemon(interval)
    if started:
        success(f"守护进程已启动（PID {pid}），每 {interval} 秒刷新一次缓存。")
        info("首次刷新在后台进行，可使用 [luna.pkg]luna daemon status[/] 查看进度。")
    else:
        info(f"守护进程已经在运行（PID {pid}）。")


@add_command(daemon_app, "stop", ())
def daemon_stop_cmd() -> None:
    """停止后台守护进程。"""
    stopped, pid = stop_daemon()
    if stopped:
        success(f"已停止守护进程（PID {pid}）。")
    else:
        info("守护进程当前没有运行。")


@daemon_app.command("status")
def daemon_status_cmd() -> None:
    """查看守护进程运行状态。"""
    render_status()


@daemon_app.command("refresh")
def daemon_refresh_cmd() -> None:
    """立即在前台刷新一次缓存（版本、可用性和更新检查）。"""
    summary = refresh_now()
    message = (
        "缓存已刷新："
        f"可用 {summary.get('available', 0)} 个管理器，"
        f"版本 {summary.get('versions', 0)} 个，"
        f"可升级 {summary.get('outdated_packages', 0)} 个。"
    )
    skipped = summary.get("outdated_skipped")
    if isinstance(skipped, list) and skipped:
        message += f" 跳过了检查失败的管理器：{'、'.join(str(name) for name in skipped)}。"
    success(message)


@daemon_app.command("log")
def daemon_log_cmd(
    lines: Annotated[
        int,
        typer.Option("-n", "--lines", help="显示最近多少行日志"),
    ] = 20,
) -> None:
    """查看守护进程日志。"""
    if lines <= 0:
        raise LunaError("--lines 必须是正整数。")
    path = log_file()
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        info(f"还没有日志文件：{path}")
        return
    if not content:
        info("日志文件还是空的。")
        return
    for line in content[-lines:]:
        console.print(Text(line, style="luna.desc"))
    info(f"日志文件：{path}")
