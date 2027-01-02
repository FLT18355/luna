"""snapshot / restore 命令：导出当前 luna use 管理器的包快照并从快照恢复。"""

from __future__ import annotations

import shlex
import sys
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna import __version__
from luna.commands._helpers import add_command, auto_confirm, complete_manager
from luna.config import load_config
from luna.errors import LunaError
from luna.models import InstallOptions
from luna.registry import resolve_default, resolve_manager
from luna.runner import execute
from luna.theme import console, info, success, warn

DEFAULT_SNAPSHOT = "luna-snapshot.toml"
SNAPSHOT_SCHEMA = 1

# 这些管理器的 list_installed() 读取的是全局包 / 工具，恢复时需要对应的全局安装参数。
GLOBAL_SNAPSHOT_MANAGERS = frozenset({"bun", "npm", "pnpm", "yarn", "mise", "uv"})


def _snapshot_target_names(explicit: list[str] | None, default: str | None) -> list[str]:
    """确定快照要统计哪些管理器，保持配置和使用顺序。"""
    if explicit:
        names: list[str] = []
        for value in explicit:
            cls = resolve_manager(value)
            if cls.name not in names:
                names.append(cls.name)
        return names

    config = load_config()
    names = []
    for name in (*config.enabled, config.default):
        if not name:
            continue
        try:
            cls = resolve_manager(name)
        except LunaError:
            warn(f"配置里的管理器 {name!r} 无效，已跳过。")
            continue
        if cls.name not in names:
            names.append(cls.name)
    if not names:
        try:
            detected = default or resolve_default()
        except LunaError:
            detected = None
        if detected:
            names.append(detected)
    return names


def _write_snapshot(path_text: str, content: str) -> None:
    if path_text == "-":
        sys.stdout.write(content)
        return
    path = Path(path_text)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        raise LunaError(f"无法写入快照文件 {path}：{exc}") from exc


def register(app: typer.Typer) -> None:
    @add_command(app, "snapshot", ("snap",))
    def snapshot_cmd(
        output: Annotated[
            str,
            typer.Option(
                "-o",
                "--output",
                help="快照输出路径（默认在当前目录生成 luna-snapshot.toml；用 - 输出到标准输出）",
            ),
        ] = DEFAULT_SNAPSHOT,
        managers: Annotated[
            list[str] | None,
            typer.Option(
                "-m",
                "--manager",
                autocompletion=complete_manager,
                help="只统计指定管理器（可重复；默认统计 luna use 纳入的全部管理器）",
            ),
        ] = None,
    ) -> None:
        """在当前目录生成 luna 包快照（TOML），方便迁移到另一台机器。

        默认统计通过 `luna use` 纳入 luna 的所有包管理器，以及配置里的默认管理器；
        如果都未设置，则退回使用自动探测出的默认管理器。版本号会写入快照作为记录，
        恢复时按包名安装。

        [dim]示例：[/dim]
        [luna.pkg]luna snapshot[/] — 在当前目录生成 luna-snapshot.toml
        [luna.pkg]luna snapshot -o backup.toml[/] — 写入指定文件
        [luna.pkg]luna snapshot -m pacman -m npm[/] — 只统计指定管理器
        [luna.pkg]luna snapshot -o -[/] — 输出到标准输出
        """
        try:
            detected_default = resolve_default()
        except LunaError:
            detected_default = None
        target_names = _snapshot_target_names(managers, detected_default)
        if not target_names:
            raise LunaError(
                "还没有可统计的包管理器。请先运行 luna use <管理器> 纳入要使用的管理器。"
            )

        packages_by_manager: dict[str, dict[str, str]] = {}
        captured: list[str] = []
        failures: list[tuple[str, str]] = []
        for name in target_names:
            try:
                cls = resolve_manager(name)
            except LunaError as exc:
                failures.append((name, str(exc)))
                continue
            if not cls.available():
                failures.append((name, f"未检测到（找不到命令 {cls.executable}）"))
                continue
            if not cls.supports("list"):
                failures.append((name, "不支持列出已安装的包"))
                continue
            try:
                packages = cls().list_installed()
            except Exception as exc:  # noqa: BLE001 - 单个管理器失败不影响其他管理器
                failures.append((name, str(exc)))
                continue
            captured.append(cls.name)
            table: dict[str, str] = {}
            for package in sorted(packages, key=lambda item: item.name.lower()):
                version = package.version or ""
                if package.name not in table:
                    table[package.name] = version
                elif not table[package.name] and version:
                    table[package.name] = version
            packages_by_manager[cls.name] = table

        if failures:
            for manager_name, reason in failures:
                warn(f"{manager_name} 未统计：{reason}")
        if not captured:
            raise LunaError("没有成功读取任何管理器的已安装包，无法生成快照。")

        config = load_config()
        default_name = config.default or detected_default
        data: dict[str, Any] = {
            "schema": SNAPSHOT_SCHEMA,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "luna_version": __version__,
        }
        if default_name:
            data["default"] = default_name
        data["managers"] = captured
        data["packages"] = packages_by_manager

        import tomli_w

        header = [
            "# luna 包快照（TOML）",
            "# 在另一台机器上运行 `luna restore luna-snapshot.toml` 即可恢复安装；",
            "# 版本号仅作记录，恢复时按包名安装，已安装的包默认会跳过。",
        ]
        content = "\n".join(header) + "\n" + tomli_w.dumps(data)
        _write_snapshot(output, content)

        total = sum(len(table) for table in packages_by_manager.values())
        if output == "-":
            return
        success(
            f"快照已写入 {Path(output)}：{len(captured)} 个管理器，共 {total} 个包。"
        )
        info(f"在另一台机器上运行：luna restore {shlex.quote(str(Path(output)))}")

    @add_command(app, "restore", ("apply",))
    def restore_cmd(
        file: Annotated[
            str | None,
            typer.Argument(help="快照文件路径（默认使用当前目录的 luna-snapshot.toml）"),
        ] = None,
        force: Annotated[
            bool,
            typer.Option("--force", help="即使包已经安装也重新执行安装命令"),
        ] = False,
        trust: Annotated[
            bool,
            typer.Option("--trust", help="信任安装脚本（仅对支持的管理器如 bun 生效）"),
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
        """根据 luna 快照安装包，默认跳过已经安装的包。

        [dim]示例：[/dim]
        [luna.pkg]luna restore[/] — 使用当前目录的 luna-snapshot.toml
        [luna.pkg]luna restore backup.toml --dry-run[/] — 预览将要执行的安装命令
        [luna.pkg]luna restore luna-snapshot.toml -y[/] — 自动确认恢复
        """
        path = Path(file or DEFAULT_SNAPSHOT)
        if not path.is_file():
            raise LunaError(
                f"找不到快照文件 {path}。请在快照所在目录运行，或显式指定文件路径。"
            )
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise LunaError(f"无法读取快照文件 {path}：{exc}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise LunaError(f"快照文件格式有误 {path}：{exc}") from exc

        schema = data.get("schema")
        if schema != SNAPSHOT_SCHEMA:
            raise LunaError(
                f"不支持的快照格式 schema={schema!r}（当前支持 {SNAPSHOT_SCHEMA}）。"
            )
        raw_packages = data.get("packages")
        if not isinstance(raw_packages, dict):
            raise LunaError(f"快照文件缺少有效的 [packages] 表：{path}")

        yes = auto_confirm(yes)
        pending: list[Any] = []
        groups: list[tuple[str, list[str]]] = []
        skipped_managers: list[str] = []

        for manager_name, entries in raw_packages.items():
            if not isinstance(manager_name, str) or not isinstance(entries, dict):
                warn(f"快照里的 packages.{manager_name!r} 格式无效，已跳过。")
                continue
            names = [
                package_name.strip()
                for package_name in entries
                if isinstance(package_name, str) and package_name.strip()
            ]
            if not names:
                continue
            try:
                cls = resolve_manager(manager_name)
            except LunaError as exc:
                warn(f"跳过未知管理器 {manager_name}：{exc}")
                continue
            if not cls.available():
                warn(
                    f"未检测到 {cls.name}（找不到命令 {cls.executable}），"
                    f"已跳过对应的 {len(names)} 个包。"
                )
                skipped_managers.append(cls.name)
                continue
            if not cls.supports("install"):
                warn(f"{cls.name} 不支持安装，已跳过对应的 {len(names)} 个包。")
                skipped_managers.append(cls.name)
                continue

            existing: set[str] = set()
            if not force and cls.supports("list"):
                try:
                    existing = {package.name for package in cls().list_installed()}
                except Exception as exc:  # noqa: BLE001 - 读不到已安装列表时继续尝试安装
                    warn(f"{cls.name} 读取已安装列表失败，将尝试安装全部包：{exc}")

            missing = [name for name in names if name not in existing]
            skipped_existing = len(names) - len(missing)
            if skipped_existing:
                info(f"{cls.name}：跳过 {skipped_existing} 个已安装的包。")
            if not missing:
                continue

            opts = InstallOptions(
                global_=cls.name in GLOBAL_SNAPSHOT_MANAGERS and cls.supports_global,
                trust=trust and cls.supports_trust,
                yes=yes,
            )
            try:
                commands = cls().install(missing, opts)
            except LunaError as exc:
                warn(f"{cls.name} 生成安装命令失败，已跳过：{exc}")
                continue
            if commands:
                pending.extend(commands)
                groups.append((cls.name, missing))

        if not pending:
            if skipped_managers:
                info(f"没有可安装的包（跳过未就绪的管理器：{'、'.join(skipped_managers)}）。")
            else:
                info("快照里的包都已经安装，或没有需要恢复的包。")
            return

        total = sum(len(names) for _, names in groups)
        console.print(
            f"[luna.brand]恢复快照[/] [luna.desc]从[/] [luna.pkg]{path}[/] "
            f"[luna.desc]安装 {total} 个包（{len(groups)} 个管理器）[/]"
        )
        table = Table(
            box=box.SIMPLE_HEAD,
            show_header=True,
            header_style="luna.manager",
            padding=(0, 1),
            expand=False,
        )
        table.add_column("MANAGER", no_wrap=True)
        table.add_column("PACKAGES", justify="right", no_wrap=True)
        table.add_column("PREVIEW", overflow="ellipsis", max_width=72)
        for manager_name, names in groups:
            preview = "、".join(names[:5]) + (" …" if len(names) > 5 else "")
            table.add_row(
                Text(manager_name, style="luna.manager"),
                Text(str(len(names)), style="luna.version"),
                Text(preview, style="luna.desc"),
            )
        console.print(table)
        if skipped_managers:
            info(f"已跳过未就绪的管理器：{'、'.join(skipped_managers)}。")
        execute(pending, dry_run=dry_run, ask=not yes)
