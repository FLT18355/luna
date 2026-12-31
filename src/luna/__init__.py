"""luna —— 统一多个包管理器的命令行工具。"""

from __future__ import annotations

import sys

__version__ = "0.1.4"


def main() -> None:
    """控制台脚本入口。

    无参数、版本、配置读取、缓存清理、守护进程和 ``skills path`` 等高频命令
    走轻量快速路径，避免加载 Typer / Rich；普通命令也会按需只加载需要的模块。
    """
    from luna.fastpath import dispatch_fast_path

    if dispatch_fast_path(sys.argv[1:]):
        return
    from luna.cli import main as cli_main

    cli_main()
