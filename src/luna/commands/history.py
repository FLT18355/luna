"""history 命令：查看 luna 执行过的底层命令。"""

from __future__ import annotations

import json
import shlex
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.commands._helpers import add_command
from luna.config import load_config
from luna.errors import LunaError
from luna.history import clear_history, history_path, read_history
from luna.theme import console, info, success


def register(app: typer.Typer) -> None:
    @add_command(app, "history", ("hist",))
    def history_cmd(
        limit: Annotated[
            int,
            typer.Option("-n", "--limit", help="显示最近多少条记录，0 表示显示全部"),
        ] = 20,
        search: Annotated[
            str | None,
            typer.Option("-s", "--search", help="按关键词过滤历史命令"),
        ] = None,
        clear: Annotated[
            bool,
            typer.Option("--clear", help="清空操作历史"),
        ] = False,
        json_output: Annotated[
            bool,
            typer.Option("--json", help="以 JSON Lines 格式输出，方便脚本处理"),
        ] = False,
    ) -> None:
        """查看 luna 实际执行过的底层命令历史。

        只有真正执行的命令会被记录（dry-run 不记录），可通过
        [luna.pkg]luna config set history_enabled false[/] 关闭记录。

        [dim]示例：[/dim]
        [luna.pkg]luna history[/] — 查看最近 20 条
        [luna.pkg]luna history -n 5[/] — 查看最近 5 条
        [luna.pkg]luna history -s pacman[/] — 只看包含 pacman 的记录
        [luna.pkg]luna history --clear[/] — 清空历史
        """
        if limit < 0:
            raise LunaError("--limit 不能是负数。")

        if clear:
            count = clear_history()
            if count == 0:
                info("历史记录已经是空的。")
            else:
                success(f"已清空 {count} 条历史记录。")
            return

        config = load_config()
        entries = read_history()
        if not entries:
            info("还没有操作历史。执行安装、升级等命令后会自动记录。")
            if not config.history_enabled:
                info("操作历史记录当前已关闭，可用 luna config set history_enabled true 开启。")
            return

        if search:
            keyword = search.lower()
            entries = [
                entry for entry in entries if keyword in shlex.join(entry.argv).lower()
            ]
            if not entries:
                info(f"没有找到包含 {search!r} 的历史命令。")
                return

        total = len(entries)
        if limit > 0:
            entries = entries[-limit:]

        if json_output:
            for entry in entries:
                payload = {
                    "time": int(entry.time),
                    "when": entry.when,
                    "command": shlex.join(entry.argv),
                }
                typer.echo(json.dumps(payload, ensure_ascii=False))
            return

        table = Table(
            box=box.SIMPLE_HEAD,
            show_header=True,
            header_style="luna.manager",
            padding=(0, 1),
            expand=False,
        )
        table.add_column("TIME", no_wrap=True)
        table.add_column("COMMAND", overflow="ellipsis")
        for entry in reversed(entries):
            table.add_row(
                Text(entry.when, style="luna.desc"),
                Text(shlex.join(entry.argv), style="luna.cmd"),
            )

        console.print(f"[luna.brand]操作历史[/] [luna.desc]最近 {len(entries)} / 共 {total} 条[/]")
        console.print(table)
        if not config.history_enabled:
            info("操作历史记录当前已关闭，可用 luna config set history_enabled true 开启。")
        info(f"历史文件：{history_path()}")
