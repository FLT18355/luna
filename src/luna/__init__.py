"""luna —— 统一多个包管理器的命令行工具。"""

from __future__ import annotations

import sys

__version__ = "0.1.5"


def main() -> None:
    """控制台脚本入口。

    无参数、版本、配置读取、缓存清理、守护进程和 ``skills path`` 等高频命令
    走轻量快速路径，避免加载 Typer / Rich；普通命令也会按需只加载需要的模块。
    """
    import os

    # Shell 补全脚本会带着 COMPLETE 环境变量、以空参数调用 luna，
    # 此时必须交给 Typer 输出候选，不能走欢迎页快速路径。
    in_completion = any(
        key.startswith("_") and "_COMPLETE" in key for key in os.environ
    )
    if not in_completion:
        from luna.fastpath import dispatch_fast_path

        if dispatch_fast_path(sys.argv[1:]):
            return
    from luna.cli import main as cli_main

    cli_main()
