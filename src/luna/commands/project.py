"""project 命令组：管理当前目录的 uv 项目（喵~）。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.commands._helpers import (
    add_command,
    auto_confirm,
    complete_project_bump,
    complete_project_dependency,
    complete_project_extra,
    complete_project_group,
    complete_vcs,
)
from luna.errors import LunaError
from luna.runner import Command, capture, execute
from luna.theme import console, info, success, warn
from luna.uv_project import (
    UvProject,
    UvProjectError,
    find_project_root,
    load_uv_project,
    short_project_summary,
)

project_app = typer.Typer(
    help=(
        "管理当前目录的 uv 项目：查看状态、初始化、添加 / 移除依赖、sync、lock、"
        "run、tree、version 和升级依赖。"
    ),
    no_args_is_help=False,
    invoke_without_command=True,
    rich_markup_mode="rich",
)

BUMP_VALUES = ("major", "minor", "patch", "stable", "alpha", "beta", "rc", "post", "dev")


def _echo_json(payload: object) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def _require_uv() -> None:
    """确认 uv 可用，否则给出友好的提示。"""
    if shutil.which("uv") is None:
        raise LunaError(
            "未检测到 uv；可运行 luna i uv:uv -g 或参考 https://docs.astral.sh/uv/ 安装。"
        )


def _require_project(*, pyproject_required: bool = True) -> UvProject:
    """读取当前目录所属的 uv 项目，找不到时提示使用 init。"""
    root = find_project_root()
    if root is None:
        raise LunaError(
            "当前目录不是 uv 项目（找不到 pyproject.toml 或 uv.lock）；"
            "可用 luna project init 初始化。"
        )
    if pyproject_required and not (root / "pyproject.toml").is_file():
        raise LunaError(
            f"项目根目录缺少 pyproject.toml：{root}；可用 luna project init 初始化。"
        )
    try:
        return load_uv_project(root)
    except UvProjectError as exc:
        raise LunaError(str(exc)) from exc


def _uv_command(root: Path, args: list[str]) -> Command:
    return Command(["uv", "--directory", str(root), *args])


def _execute_uv(root: Path, args: list[str], *, dry_run: bool = False, ask: bool = False) -> None:
    _require_uv()
    execute([_uv_command(root, args)], dry_run=dry_run, ask=ask)


def _uv_info() -> dict[str, object]:
    path = shutil.which("uv")
    version = ""
    if path:
        completed = capture(["uv", "--version"], timeout=3)
        if completed.returncode == 0:
            lines = completed.stdout.strip().splitlines()
            version = lines[0] if lines else ""
    return {"available": bool(path), "path": path or "", "version": version}


def _short_items(items: list[str], *, limit: int = 4) -> str:
    if not items:
        return "（无）"
    shown = "、".join(items[:limit])
    if len(items) > limit:
        shown += f" 等 {len(items)} 个"
    return shown


def _groups_summary(groups: dict[str, list[str]]) -> str:
    if not groups:
        return "（无）"
    parts = [f"{name}（{len(items)}）" for name, items in groups.items()]
    return " · ".join(parts)


def _status_payload(project: UvProject, uv: dict[str, object]) -> dict[str, object]:
    return {
        "project": {
            "root": str(project.root),
            "name": project.name,
            "version": project.version,
            "description": project.description,
            "requiresPython": project.requires_python,
            "pythonVersionFile": project.python_version,
            "dependencies": list(project.dependencies),
            "optionalDependencies": {
                key: list(value) for key, value in project.optional_dependencies.items()
            },
            "dependencyGroups": {
                key: list(value) for key, value in project.dependency_groups.items()
            },
            "buildBackend": project.build_backend,
            "isPackage": project.is_package,
            "lock": {
                "exists": project.has_lock,
                "path": str(project.lock_file) if project.lock_file else "",
                "packages": project.lock_packages,
                "version": project.lock_version,
            },
            "venv": {
                "exists": project.has_venv,
                "path": str(project.venv) if project.venv else "",
                "python": project.venv_python,
            },
        },
        "uv": uv,
        "summary": short_project_summary(project),
    }


def _render_status(*, json_output: bool = False) -> None:
    root = find_project_root()
    uv = _uv_info()
    if root is None:
        if json_output:
            _echo_json({"project": None, "uv": uv, "cwd": str(Path.cwd())})
            return
        console.print("[luna.brand]uv 项目[/] [luna.desc]当前目录没有找到 pyproject.toml 或 uv.lock[/]")
        if uv["available"]:
            info(f"uv：{uv['version'] or uv['path']}")
        else:
            warn("未检测到 uv；可运行 luna i uv:uv -g 安装。")
        info("初始化项目：[luna.pkg]luna project init[/]；已有项目请先 cd 到项目目录。")
        return

    try:
        project = load_uv_project(root)
    except UvProjectError as exc:
        raise LunaError(str(exc)) from exc

    if json_output:
        _echo_json(_status_payload(project, uv))
        return

    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column(style="luna.label", no_wrap=True)
    table.add_column()

    table.add_row("项目名称", Text(project.name, style="luna.pkg"))
    if project.version:
        table.add_row("版本", Text(project.version, style="luna.version"))
    if project.description:
        table.add_row("描述", Text(project.description, style="luna.desc"))
    python_parts: list[str] = []
    if project.requires_python:
        python_parts.append(f"requires-python {project.requires_python}")
    if project.python_version:
        python_parts.append(f".python-version {project.python_version}")
    table.add_row("Python", Text(" · ".join(python_parts) or "（未指定）", style="luna.desc"))

    kind = (
        f"可构建包（{project.build_backend or '已配置 build-system'}）"
        if project.is_package
        else "应用 / 虚拟项目"
    )
    table.add_row("项目类型", Text(kind, style="luna.desc"))
    table.add_row(
        "项目根目录",
        Text(str(project.root), style="luna.accent"),
    )

    deps_text = Text(
        f"{len(project.dependencies)} 个",
        style="luna.accent" if project.dependencies else "luna.desc",
    )
    if project.dependencies:
        deps_text.append(f" · {_short_items(project.dependencies)}", style="luna.desc")
    table.add_row("依赖", deps_text)
    if project.optional_dependencies:
        table.add_row(
            "可选依赖",
            Text(
                _groups_summary(project.optional_dependencies),
                style="luna.desc",
            ),
        )
    if project.dependency_groups:
        table.add_row(
            "依赖组",
            Text(_groups_summary(project.dependency_groups), style="luna.desc"),
        )

    if project.has_lock:
        lock_text = Text(str(project.lock_file), style="luna.accent")
        if project.lock_packages is not None:
            lock_text.append(f"（{project.lock_packages} 个包）", style="luna.desc")
        table.add_row("锁文件", lock_text)
    else:
        table.add_row("锁文件", Text("尚未生成（luna project lock）", style="luna.warn"))

    if project.has_venv:
        venv_text = Text(str(project.venv), style="luna.ok")
        if project.venv_python:
            venv_text.append(f"（Python {project.venv_python}）", style="luna.desc")
        table.add_row("虚拟环境", venv_text)
    else:
        table.add_row("虚拟环境", Text("尚未创建（luna project sync）", style="luna.warn"))

    if uv["available"]:
        uv_text = Text(str(uv["version"] or uv["path"]), style="luna.version")
        uv_text.append(f" · {uv['path']}", style="luna.desc")
        table.add_row("uv", uv_text)
    else:
        table.add_row("uv", Text("未检测到（luna i uv:uv -g）", style="luna.err"))

    console.print(f"[luna.brand]{project.name}[/] [luna.desc]uv 项目[/]")
    console.print(table)
    info(
        "常用：[luna.pkg]luna project add <包>[/]、[luna.pkg]luna project sync[/]、"
        "[luna.pkg]luna project run <命令>[/]、[luna.pkg]luna project tree[/]。"
    )


@project_app.callback(invoke_without_command=True)
def project_root_callback(
    ctx: typer.Context,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="不带子命令时以 JSON 输出项目信息"),
    ] = False,
) -> None:
    """不带子命令时显示当前 uv 项目的状态。"""
    if ctx.invoked_subcommand is None:
        _render_status(json_output=json_output)


@add_command(project_app, "status", ("info",))
def project_status_cmd(
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出项目信息"),
    ] = False,
) -> None:
    """查看当前 uv 项目的名称、依赖、锁文件、虚拟环境和 uv 版本。"""
    _render_status(json_output=json_output)


@add_command(project_app, "init", ())
def project_init_cmd(
    path: Annotated[
        str | None,
        typer.Argument(help="创建项目的目录；不填则在当前目录初始化"),
    ] = None,
    name: Annotated[str | None, typer.Option("--name", help="项目名称")] = None,
    lib: Annotated[bool, typer.Option("--lib", help="创建库项目")] = False,
    app: Annotated[bool, typer.Option("--app", help="创建应用程序项目")] = False,
    package: Annotated[bool, typer.Option("--package", help="创建可构建的包项目")] = False,
    no_package: Annotated[
        bool, typer.Option("--no-package", help="不创建可构建的包项目")
    ] = False,
    bare: Annotated[bool, typer.Option("--bare", help="只创建 pyproject.toml")] = False,
    python: Annotated[
        str | None,
        typer.Option("-p", "--python", help="指定 Python 版本或解释器"),
    ] = None,
    description: Annotated[
        str | None, typer.Option("--description", help="项目描述")
    ] = None,
    no_readme: Annotated[
        bool, typer.Option("--no-readme", help="不创建 README.md")
    ] = False,
    no_pin_python: Annotated[
        bool, typer.Option("--no-pin-python", help="不创建 .python-version")
    ] = False,
    vcs: Annotated[
        str | None,
        typer.Option("--vcs", help="版本控制：git 或 none", autocompletion=complete_vcs),
    ] = None,
    yes: Annotated[
        bool, typer.Option("-y", "--yes", help="自动确认，不进行交互询问")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="只显示将执行的命令，不实际运行")
    ] = False,
) -> None:
    """初始化一个新的 uv 项目（封装 uv init，喵~）。

    [dim]示例：[/dim]
    [luna.pkg]luna project init[/] — 在当前目录创建项目
    [luna.pkg]luna project init demo --app[/] — 在 demo/ 创建应用项目
    [luna.pkg]luna project init --lib -p 3.14[/] — 创建库项目并写入 Python 版本
    """
    if lib and app:
        raise LunaError("--lib 和 --app 不能同时使用。")
    if package and no_package:
        raise LunaError("--package 和 --no-package 不能同时使用。")
    if vcs is not None and vcs not in {"git", "none"}:
        raise LunaError("--vcs 只能是 git 或 none。")

    args = ["init"]
    if lib:
        args.append("--lib")
    if app:
        args.append("--app")
    if package:
        args.append("--package")
    if no_package:
        args.append("--no-package")
    if bare:
        args.append("--bare")
    if name:
        args.extend(["--name", name])
    if description:
        args.extend(["--description", description])
    if vcs:
        args.extend(["--vcs", vcs])
    if python:
        args.extend(["--python", python])
    if no_readme:
        args.append("--no-readme")
    if no_pin_python:
        args.append("--no-pin-python")
    if path:
        args.append(path)

    yes = auto_confirm(yes)
    _execute_uv(Path.cwd(), args, dry_run=dry_run, ask=not yes)
    if not dry_run:
        target = Path(path or ".").expanduser()
        if not target.is_absolute():
            target = Path.cwd() / target
        info(f"项目目录：{target.resolve()}；可用 [luna.pkg]luna project[/] 查看状态。")


@add_command(project_app, "add", ("a",))
def project_add_cmd(
    packages: Annotated[
        list[str] | None,
        typer.Argument(help="要添加的依赖（PEP 508 写法，可多个）"),
    ] = None,
    requirements: Annotated[
        list[str] | None,
        typer.Option("-r", "--requirements", help="从 requirements 文件添加依赖，可重复"),
    ] = None,
    dev: Annotated[
        bool, typer.Option("-D", "--dev", help="添加到 dev 依赖组")
    ] = False,
    group: Annotated[
        str | None,
        typer.Option("--group", help="添加到指定依赖组", autocompletion=complete_project_group),
    ] = None,
    optional: Annotated[
        str | None,
        typer.Option("--optional", help="添加到指定 extra", autocompletion=complete_project_extra),
    ] = None,
    editable: Annotated[
        bool, typer.Option("-e", "--editable", help="作为可编辑依赖添加（本地路径）")
    ] = False,
    no_sync: Annotated[
        bool, typer.Option("--no-sync", help="只更新依赖和锁文件，不同步环境")
    ] = False,
    upgrade: Annotated[
        bool, typer.Option("-U", "--upgrade", help="允许升级已有依赖版本")
    ] = False,
    yes: Annotated[
        bool, typer.Option("-y", "--yes", help="自动确认，不进行交互询问")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="只显示将执行的命令，不实际运行")
    ] = False,
) -> None:
    """向当前 uv 项目添加依赖（封装 uv add，喵~）。

    [dim]示例：[/dim]
    [luna.pkg]luna project add requests[/]
    [luna.pkg]luna project add pytest ruff -D[/]
    [luna.pkg]luna project add -r requirements.txt[/]
    [luna.pkg]luna project add httpx --optional http --no-sync[/]
    """
    package_list = packages or []
    if not package_list and not requirements:
        raise LunaError("请至少指定一个依赖，或使用 -r/--requirements 指定文件。")
    destinations = sum(bool(value) for value in (dev, group, optional))
    if destinations > 1:
        raise LunaError("--dev、--group 和 --optional 不能同时使用。")

    project = _require_project()
    args = ["add"]
    if dev:
        args.append("--dev")
    if group:
        args.extend(["--group", group])
    if optional:
        args.extend(["--optional", optional])
    if editable:
        args.append("--editable")
    if no_sync:
        args.append("--no-sync")
    if upgrade:
        args.append("--upgrade")
    for item in requirements or []:
        args.extend(["--requirements", item])
    args.extend(package_list)

    yes = auto_confirm(yes)
    _execute_uv(project.root, args, dry_run=dry_run, ask=not yes)
    if not dry_run:
        info("依赖已更新；可用 [luna.pkg]luna project tree[/] 查看依赖树。")


@add_command(project_app, "remove", ("rm", "uninstall"))
def project_remove_cmd(
    packages: Annotated[
        list[str] | None,
        typer.Argument(
            help="要移除的依赖名称，可多个",
            autocompletion=complete_project_dependency,
        ),
    ] = None,
    dev: Annotated[
        bool, typer.Option("-D", "--dev", help="从 dev 依赖组移除")
    ] = False,
    group: Annotated[
        str | None,
        typer.Option("--group", help="从指定依赖组移除", autocompletion=complete_project_group),
    ] = None,
    optional: Annotated[
        str | None,
        typer.Option("--optional", help="从指定 extra 移除", autocompletion=complete_project_extra),
    ] = None,
    no_sync: Annotated[
        bool, typer.Option("--no-sync", help="只更新依赖和锁文件，不同步环境")
    ] = False,
    yes: Annotated[
        bool, typer.Option("-y", "--yes", help="自动确认，不进行交互询问")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="只显示将执行的命令，不实际运行")
    ] = False,
) -> None:
    """从当前 uv 项目移除依赖（封装 uv remove，喵~）。

    [dim]示例：[/dim]
    [luna.pkg]luna project remove requests[/]
    [luna.pkg]luna project remove pytest -D[/]
    """
    package_list = packages or []
    if not package_list:
        raise LunaError("请至少指定一个要移除的依赖，例如：luna project remove requests。")
    destinations = sum(bool(value) for value in (dev, group, optional))
    if destinations > 1:
        raise LunaError("--dev、--group 和 --optional 不能同时使用。")

    project = _require_project()
    args = ["remove"]
    if dev:
        args.append("--dev")
    if group:
        args.extend(["--group", group])
    if optional:
        args.extend(["--optional", optional])
    if no_sync:
        args.append("--no-sync")
    args.extend(package_list)

    yes = auto_confirm(yes)
    _execute_uv(project.root, args, dry_run=dry_run, ask=not yes)
    if not dry_run:
        info("依赖已移除；可用 [luna.pkg]luna project status[/] 确认项目状态。")


@add_command(project_app, "sync", ())
def project_sync_cmd(
    extras: Annotated[
        list[str] | None,
        typer.Option("--extra", help="包含指定 extra，可重复", autocompletion=complete_project_extra),
    ] = None,
    all_extras: Annotated[
        bool, typer.Option("--all-extras", help="包含所有 extra")
    ] = False,
    no_dev: Annotated[
        bool, typer.Option("--no-dev", help="不同步 dev 依赖组")
    ] = False,
    only_dev: Annotated[
        bool, typer.Option("--only-dev", help="只同步 dev 依赖组")
    ] = False,
    groups: Annotated[
        list[str] | None,
        typer.Option("--group", help="包含指定依赖组，可重复", autocompletion=complete_project_group),
    ] = None,
    only_groups: Annotated[
        list[str] | None,
        typer.Option(
            "--only-group",
            help="只同步指定依赖组，可重复",
            autocompletion=complete_project_group,
        ),
    ] = None,
    all_groups: Annotated[
        bool, typer.Option("--all-groups", help="包含所有依赖组")
    ] = False,
    upgrade: Annotated[
        bool, typer.Option("-U", "--upgrade", help="允许升级依赖")
    ] = False,
    locked: Annotated[
        bool, typer.Option("--locked", help="要求 uv.lock 保持不变")
    ] = False,
    frozen: Annotated[
        bool, typer.Option("--frozen", help="不更新 uv.lock")
    ] = False,
    no_install_project: Annotated[
        bool, typer.Option("--no-install-project", help="不安装当前项目")
    ] = False,
    python: Annotated[
        str | None,
        typer.Option("-p", "--python", help="指定同步环境使用的 Python"),
    ] = None,
    yes: Annotated[
        bool, typer.Option("-y", "--yes", help="自动确认，不进行交互询问")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="只显示将执行的命令，不实际运行")
    ] = False,
) -> None:
    """同步当前 uv 项目的虚拟环境和锁文件（封装 uv sync，喵~）。

    [dim]示例：[/dim]
    [luna.pkg]luna project sync[/]
    [luna.pkg]luna project sync --all-extras --all-groups[/]
    [luna.pkg]luna project sync --no-dev --frozen[/]
    """
    if no_dev and only_dev:
        raise LunaError("--no-dev 和 --only-dev 不能同时使用。")
    if locked and frozen:
        raise LunaError("--locked 和 --frozen 不能同时使用。")

    project = _require_project()
    args = ["sync"]
    for extra in extras or []:
        args.extend(["--extra", extra])
    if all_extras:
        args.append("--all-extras")
    if no_dev:
        args.append("--no-dev")
    if only_dev:
        args.append("--only-dev")
    for group in groups or []:
        args.extend(["--group", group])
    for group in only_groups or []:
        args.extend(["--only-group", group])
    if all_groups:
        args.append("--all-groups")
    if upgrade:
        args.append("--upgrade")
    if locked:
        args.append("--locked")
    if frozen:
        args.append("--frozen")
    if no_install_project:
        args.append("--no-install-project")
    if python:
        args.extend(["--python", python])

    yes = auto_confirm(yes)
    _execute_uv(project.root, args, dry_run=dry_run, ask=not yes)
    if not dry_run:
        info("环境已同步；可用 [luna.pkg]luna project run <命令>[/] 在环境中运行命令。")


@add_command(project_app, "lock", ())
def project_lock_cmd(
    upgrade: Annotated[
        bool, typer.Option("-U", "--upgrade", help="允许升级已有依赖版本")
    ] = False,
    upgrade_packages: Annotated[
        list[str] | None,
        typer.Option(
            "-P",
            "--upgrade-package",
            help="只升级指定包，可重复",
            autocompletion=complete_project_dependency,
        ),
    ] = None,
    check: Annotated[
        bool, typer.Option("--check", help="只检查 uv.lock 是否最新，不写入")
    ] = False,
    yes: Annotated[
        bool, typer.Option("-y", "--yes", help="自动确认，不进行交互询问")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="只显示将执行的命令，不实际运行")
    ] = False,
) -> None:
    """更新当前 uv 项目的 uv.lock（封装 uv lock，喵~）。

    [dim]示例：[/dim]
    [luna.pkg]luna project lock[/]
    [luna.pkg]luna project lock --upgrade[/]
    [luna.pkg]luna project lock -P requests[/]
    [luna.pkg]luna project lock --check[/]
    """
    if check and (upgrade or upgrade_packages):
        raise LunaError("--check 不能和 --upgrade / --upgrade-package 同时使用。")

    project = _require_project()
    args = ["lock"]
    if check:
        args.append("--check")
    if upgrade:
        args.append("--upgrade")
    for package in upgrade_packages or []:
        args.extend(["--upgrade-package", package])

    yes = auto_confirm(yes)
    _execute_uv(
        project.root,
        args,
        dry_run=dry_run,
        ask=not yes and not check,
    )
    if not dry_run and not check:
        info("锁文件已更新；可用 [luna.pkg]luna project sync[/] 同步环境。")


@add_command(
    project_app,
    "run",
    (),
    context_settings={
        "allow_extra_args": True,
        "ignore_unknown_options": True,
        "allow_interspersed_args": False,
    },
)
def project_run_cmd(
    ctx: typer.Context,
    no_sync: Annotated[
        bool, typer.Option("--no-sync", help="运行前不同步环境")
    ] = False,
    python: Annotated[
        str | None,
        typer.Option("-p", "--python", help="指定运行命令使用的 Python"),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="只显示将执行的命令，不实际运行")
    ] = False,
) -> None:
    """在项目虚拟环境中运行命令（封装 uv run，喵~）。

    命令及其参数会原样传给 uv run；命令自身带选项时请放在命令后面。

    [dim]示例：[/dim]
    [luna.pkg]luna project run python -V[/]
    [luna.pkg]luna project run pytest -q[/]
    [luna.pkg]luna project run --no-sync python -c "print('hi')"[/]
    """
    command = list(ctx.args)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise LunaError(
            "请指定要运行的命令，例如：luna project run python -V 或 luna project run pytest -q。"
        )

    project = _require_project()
    args = ["run"]
    if no_sync:
        args.append("--no-sync")
    if python:
        args.extend(["--python", python])
    args.extend(command)
    _execute_uv(project.root, args, dry_run=dry_run)


@add_command(project_app, "tree", ())
def project_tree_cmd(
    depth: Annotated[
        int | None,
        typer.Option("-d", "--depth", help="依赖树最大深度"),
    ] = None,
    no_dev: Annotated[
        bool, typer.Option("--no-dev", help="不显示 dev 依赖组")
    ] = False,
    all_groups: Annotated[
        bool, typer.Option("--all-groups", help="显示所有依赖组")
    ] = False,
    outdated: Annotated[
        bool, typer.Option("--outdated", help="显示每个包的最新可用版本")
    ] = False,
    show_sizes: Annotated[
        bool, typer.Option("--show-sizes", help="显示压缩后的 wheel 大小")
    ] = False,
    invert: Annotated[
        bool, typer.Option("--invert", help="显示反向依赖树")
    ] = False,
    package: Annotated[
        str | None,
        typer.Option("--package", help="只显示指定包", autocompletion=complete_project_dependency),
    ] = None,
) -> None:
    """显示当前 uv 项目的依赖树（封装 uv tree，喵~）。

    默认在项目根目录运行。示例：[luna.pkg]luna project tree -d 1[/]
    """
    if depth is not None and depth < 1:
        raise LunaError("--depth 必须大于 0。")
    project = _require_project()
    args = ["tree"]
    if depth is not None:
        args.extend(["--depth", str(depth)])
    if no_dev:
        args.append("--no-dev")
    if all_groups:
        args.append("--all-groups")
    if outdated:
        args.append("--outdated")
    if show_sizes:
        args.append("--show-sizes")
    if invert:
        args.append("--invert")
    if package:
        args.extend(["--package", package])
    _execute_uv(project.root, args)


@add_command(project_app, "version", ())
def project_version_cmd(
    value: Annotated[
        str | None,
        typer.Argument(help="要设置的新版本号；不填则显示当前版本"),
    ] = None,
    bump: Annotated[
        str | None,
        typer.Option(
            "--bump",
            help="按语义版本升级：major / minor / patch / stable / alpha / beta / rc / post / dev",
            autocompletion=complete_project_bump,
        ),
    ] = None,
    short: Annotated[
        bool, typer.Option("--short", help="只输出版本号")
    ] = False,
    no_sync: Annotated[
        bool, typer.Option("--no-sync", help="更新版本后不同步环境")
    ] = False,
    yes: Annotated[
        bool, typer.Option("-y", "--yes", help="自动确认，不进行交互询问")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="只显示将执行的命令，不实际运行")
    ] = False,
) -> None:
    """读取或更新当前 uv 项目的版本号（封装 uv version，喵~）。

    [dim]示例：[/dim]
    [luna.pkg]luna project version[/] — 显示当前版本
    [luna.pkg]luna project version --bump patch[/] — 升级 patch 版本
    [luna.pkg]luna project version 1.0.0[/] — 设置指定版本
    """
    if value and bump:
        raise LunaError("新版本号（VALUE）和 --bump 不能同时使用。")
    if bump and bump not in BUMP_VALUES:
        raise LunaError(f"--bump 只能是：{', '.join(BUMP_VALUES)}。")

    project = _require_project()
    args = ["version"]
    if value:
        args.append(value)
    if bump:
        args.extend(["--bump", bump])
    if short:
        args.append("--short")
    if no_sync:
        args.append("--no-sync")
    modifying = bool(value or bump)
    if modifying:
        yes = auto_confirm(yes)
        _execute_uv(project.root, args, dry_run=dry_run, ask=not yes)
    else:
        _execute_uv(project.root, args, dry_run=dry_run)


@add_command(project_app, "upgrade", ("up",))
def project_upgrade_cmd(
    packages: Annotated[
        list[str] | None,
        typer.Argument(
            help="只升级指定依赖；不填则升级全部依赖",
            autocompletion=complete_project_dependency,
        ),
    ] = None,
    yes: Annotated[
        bool, typer.Option("-y", "--yes", help="自动确认，不进行交互询问")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="只显示将执行的命令，不实际运行")
    ] = False,
) -> None:
    """升级当前 uv 项目的依赖并同步环境（封装 uv sync --upgrade，喵~）。

    [dim]示例：[/dim]
    [luna.pkg]luna project upgrade[/]
    [luna.pkg]luna project upgrade requests httpx[/]
    """
    project = _require_project()
    args = ["sync", "--upgrade"]
    for package in packages or []:
        args.extend(["--upgrade-package", package])

    yes = auto_confirm(yes)
    _execute_uv(project.root, args, dry_run=dry_run, ask=not yes)
    if not dry_run:
        success("项目依赖已升级。")


def register(app: typer.Typer) -> None:
    """保留与其它命令模块一致的注册接口（project 是独立命令组）。"""
    app.add_typer(project_app, name="project")
