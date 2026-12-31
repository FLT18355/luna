"""skills 命令组：管理全局 skills（安装、更新、搜索、链接等）。"""

from __future__ import annotations

import json
import os
from typing import Annotated

import typer
from rich import box
from rich.table import Table
from rich.text import Text

from luna.commands._helpers import add_command, auto_confirm
from luna.errors import LunaError
from luna.runner import ask_confirm, can_prompt
from luna.skills.agents import (
    LinkOutcome,
    agent_specs,
    link_skill,
    parse_agent_selection,
    sync_links,
    unlink_skill,
)
from luna.skills.locations import installed_skill_names, skills_root
from luna.skills.lock import load_lock
from luna.skills.manager import (
    SkillActionResult,
    get_installed,
    init_skill,
    install_candidate,
    list_installed,
    plan_install_preview,
    remove_skills,
    resolve_update_names,
    search_local,
    select_candidates,
    update_skills,
)
from luna.skills.remote import search_remote
from luna.skills.sources import (
    DiscoveredSkill,
    discover_for_source,
    materialize_source,
    parse_source,
)
from luna.theme import console, info, success, warn

skills_app = typer.Typer(
    help=(
        "管理全局 skills（默认目录 ~/.agents/skills/）：安装、更新、搜索、"
        "链接到 Claude Code / OpenCode / Codex 等 agent。"
    ),
    no_args_is_help=False,
    invoke_without_command=True,
    rich_markup_mode="rich",
)

RESULT_STYLES: dict[str, str] = {
    "installed": "luna.ok",
    "updated": "luna.ok",
    "removed": "luna.ok",
    "unchanged": "luna.desc",
    "skipped": "luna.warn",
    "failed": "luna.err",
    "would-install": "luna.info",
    "would-update": "luna.info",
    "would-overwrite": "luna.warn",
    "would-remove": "luna.warn",
    "available": "luna.warn",
}

RESULT_LABELS: dict[str, str] = {
    "installed": "已安装",
    "updated": "已更新",
    "removed": "已移除",
    "unchanged": "无变化",
    "skipped": "已跳过",
    "failed": "失败",
    "would-install": "将安装",
    "would-update": "将更新",
    "would-overwrite": "将覆盖",
    "would-remove": "将移除",
    "available": "可更新",
}

LINK_LABELS: dict[str, tuple[str, str]] = {
    "linked": ("已链接", "luna.ok"),
    "unchanged": ("已存在", "luna.desc"),
    "conflict": ("冲突", "luna.warn"),
    "error": ("失败", "luna.err"),
    "removed": ("已移除", "luna.ok"),
    "would-link": ("将链接", "luna.info"),
    "would-remove": ("将移除", "luna.info"),
    "would-prune": ("将清理", "luna.info"),
    "pruned": ("已清理", "luna.ok"),
    "absent": ("无链接", "luna.desc"),
    "left": ("保留", "luna.warn"),
    "skipped": ("跳过", "luna.warn"),
}


def _echo_json(payload: object) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def _short(text: str, width: int = 64) -> str:
    clean = " ".join(text.split())
    if len(clean) <= width:
        return clean
    return clean[: width - 3] + "..."


def _short_ref(value: str) -> str:
    return value[:8] if value else "-"


def _result_status_cell(status: str) -> Text:
    return Text(
        RESULT_LABELS.get(status, status),
        style=RESULT_STYLES.get(status, "luna.desc"),
    )


def _link_status_cell(status: str) -> Text:
    label, style = LINK_LABELS.get(status, (status, "luna.desc"))
    return Text(label, style=style)


def _ensure_confirmed(prompt_text: str, *, yes: bool) -> None:
    # 喵~ 非交互环境或 -y / auto_confirm 时直接放行
    if yes or not can_prompt():
        return
    if not ask_confirm(prompt_text):
        raise LunaError("已取消，没有做任何修改。")


def _new_table(*columns: str) -> Table:
    table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="luna.manager",
        padding=(0, 1),
        expand=False,
    )
    for column in columns:
        table.add_column(column)
    return table


def render_skills_table(skills: list) -> None:
    """渲染全局 skills 列表。"""
    root = skills_root()
    if not skills:
        info(f"还没有安装任何全局 skills（目录：{root}）。")
        info("安装示例：[luna.pkg]luna skills add owner/repo[/]；搜索：[luna.pkg]luna skills search <关键词>[/]")
        return

    has_version = any(skill.meta and skill.meta.version for skill in skills)
    table = Table(
        box=box.SIMPLE_HEAD,
        show_header=True,
        header_style="luna.manager",
        padding=(0, 1),
        expand=False,
    )
    table.add_column("NAME", no_wrap=True)
    if has_version:
        table.add_column("VERSION", no_wrap=True)
    table.add_column("SOURCE", no_wrap=True, overflow="ellipsis", max_width=28)
    table.add_column("LINKED", no_wrap=True, overflow="ellipsis", max_width=28)
    table.add_column("DESCRIPTION", no_wrap=True, overflow="ellipsis", max_width=60)

    for skill in skills:
        row: list[Text] = [Text(skill.name, style="luna.pkg")]
        if has_version:
            row.append(
                Text(
                    skill.meta.version if skill.meta and skill.meta.version else "-",
                    style="luna.version",
                )
            )
        source = skill.lock.source if skill.lock and skill.lock.source else "-"
        row.append(Text(source, style="luna.desc"))
        linked = ", ".join(skill.linked_agents) if skill.linked_agents else "-"
        row.append(Text(linked, style="luna.accent" if skill.linked_agents else "luna.desc"))
        if skill.valid and skill.meta:
            row.append(Text(_short(skill.meta.description), style="luna.desc"))
        else:
            row.append(Text(f"无效：{skill.error or '缺少 SKILL.md'}", style="luna.err"))
        table.add_row(*row)

    console.print(
        f"[luna.brand]全局 skills[/] [luna.desc]共 {len(skills)} 个，目录 {root}[/]"
    )
    console.print(table)
    for skill in skills:
        if skill.meta and skill.meta.warning:
            warn(f"{skill.name}：{skill.meta.warning}")
    info(
        "安装 [luna.pkg]luna skills add <来源>[/]；更新 [luna.pkg]luna skills update[/]；"
        "查看详情 [luna.pkg]luna skills info <名称>[/]。"
    )


def _render_install_results(results: list[SkillActionResult]) -> None:
    table = _new_table("STATUS", "NAME", "SOURCE", "LINKED", "MESSAGE")
    for result in results:
        message = result.message
        link_notes = [
            f"{outcome.label}：{outcome.message or outcome.status}"
            for outcome in result.links
            if outcome.status in {"conflict", "error"}
        ]
        if link_notes:
            message = f"{message}；{'; '.join(link_notes)}" if message else "; ".join(link_notes)
        table.add_row(
            _result_status_cell(result.status),
            Text(result.name, style="luna.pkg"),
            Text(result.source or "-", style="luna.desc"),
            Text(", ".join(result.linked) or "-", style="luna.accent"),
            Text(message or "-", style="luna.desc"),
        )
    console.print(table)


def _render_update_results(results: list[SkillActionResult]) -> None:
    table = _new_table("STATUS", "NAME", "VERSION", "SOURCE", "MESSAGE")
    for result in results:
        old_value = result.old_commit or result.old_hash
        new_value = result.new_commit or result.new_hash
        if result.status == "failed":
            version = "-"
        elif result.status == "unchanged":
            version = _short_ref(old_value)
        else:
            version = f"{_short_ref(old_value)} → {_short_ref(new_value)}"
        table.add_row(
            _result_status_cell(result.status),
            Text(result.name, style="luna.pkg"),
            Text(version, style="luna.version"),
            Text(result.source or "-", style="luna.desc"),
            Text(_short(result.message, 56) or "-", style="luna.desc"),
        )
    console.print(table)


def _render_remove_results(results: list[SkillActionResult]) -> None:
    table = _new_table("STATUS", "NAME", "SOURCE", "MESSAGE")
    for result in results:
        table.add_row(
            _result_status_cell(result.status),
            Text(result.name, style="luna.pkg"),
            Text(result.source or "-", style="luna.desc"),
            Text(result.message or "-", style="luna.desc"),
        )
    console.print(table)


def _render_link_outcomes(rows: list[tuple[str, LinkOutcome]]) -> None:
    table = _new_table("STATUS", "SKILL", "AGENT", "PATH", "NOTE")
    for skill_name, outcome in rows:
        table.add_row(
            _link_status_cell(outcome.status),
            Text(skill_name, style="luna.pkg"),
            Text(outcome.label, style="luna.accent"),
            Text(outcome.path, style="luna.desc", overflow="ellipsis"),
            Text(outcome.message or "-", style="luna.desc"),
        )
    console.print(table)


def _candidate_label(candidate: DiscoveredSkill) -> str:
    if candidate.meta is not None:
        return candidate.meta.name
    return candidate.directory.name


def _render_candidates(candidates: list[DiscoveredSkill]) -> None:
    table = _new_table("NAME", "PATH", "STATUS", "DESCRIPTION")
    for candidate in candidates:
        name = _candidate_label(candidate)
        if candidate.valid and candidate.meta:
            status = Text("可用", style="luna.ok")
            description = Text(_short(candidate.meta.description), style="luna.desc")
        else:
            status = Text("无效", style="luna.err")
            description = Text(candidate.error or "无效", style="luna.err")
        table.add_row(
            Text(name, style="luna.pkg"),
            Text(candidate.rel_skill_path, style="luna.version"),
            status,
            description,
        )
    console.print(table)


def _prompt_select_skills(candidates: list[DiscoveredSkill]) -> list[DiscoveredSkill]:
    console.print("[luna.brand]来源中找到多个 skills[/]")
    table = _new_table("#", "NAME", "PATH", "DESCRIPTION")
    for index, candidate in enumerate(candidates, start=1):
        description = (
            _short(candidate.meta.description, 48)
            if candidate.meta is not None
            else candidate.error
        )
        table.add_row(
            Text(str(index), style="luna.version"),
            Text(_candidate_label(candidate), style="luna.pkg"),
            Text(candidate.rel_skill_path, style="luna.desc"),
            Text(description, style="luna.desc"),
        )
    console.print(table)
    try:
        answer = input("选择要安装的编号（如 1,3；a 全部；直接回车取消）：").strip()
    except (EOFError, KeyboardInterrupt):
        raise LunaError("已取消。") from None
    if not answer:
        raise LunaError("已取消，没有选择任何 skill。")
    if answer.lower() in {"a", "all", "*"}:
        return candidates
    selected: list[DiscoveredSkill] = []
    seen: set[int] = set()
    for part in answer.replace(",", " ").split():
        if not part.isdigit():
            raise LunaError(f"无效的选择：{part}（请输入编号，例如 1,3）")
        index = int(part)
        if index < 1 or index > len(candidates):
            raise LunaError(f"编号超出范围：{index}（1-{len(candidates)}）")
        if index not in seen:
            seen.add(index)
            selected.append(candidates[index - 1])
    if not selected:
        raise LunaError("已取消，没有选择任何 skill。")
    return selected


def _skill_files(path, *, limit: int = 100) -> list[str]:
    files: list[str] = []
    if not path.is_dir():
        return files
    for current, dirs, names in os.walk(path):
        dirs[:] = sorted(
            name for name in dirs if name not in {".git", "node_modules", "__pycache__"}
        )
        current_path = path / os.path.relpath(current, path)
        for name in sorted(names):
            rel = (current_path / name).relative_to(path).as_posix()
            files.append(rel)
            if len(files) >= limit:
                return files
    return files


@skills_app.callback(invoke_without_command=True)
def skills_root_callback(
    ctx: typer.Context,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="不带子命令时以 JSON 输出已安装的 skills"),
    ] = False,
) -> None:
    """不带子命令时列出已安装的全局 skills。"""
    if ctx.invoked_subcommand is None:
        skills = list_installed()
        if json_output:
            _echo_json([skill.to_dict() for skill in skills])
            return
        render_skills_table(skills)


@add_command(skills_app, "list", ("ls",))
def skills_list_cmd(
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出，方便脚本处理"),
    ] = False,
) -> None:
    """列出已安装的全局 skills。"""
    skills = list_installed()
    if json_output:
        _echo_json([skill.to_dict() for skill in skills])
        return
    render_skills_table(skills)


@add_command(skills_app, "install", ("i", "add"))
def skills_install_cmd(
    source: Annotated[
        str,
        typer.Argument(
            help="skills 来源：GitHub 简写 owner/repo、GitHub/Git 链接或本地目录"
        ),
    ],
    skill: Annotated[
        list[str] | None,
        typer.Option(
            "-s",
            "--skill",
            help="只安装指定名称或通配符匹配的 skill，可重复或逗号分隔；* 表示全部",
        ),
    ] = None,
    exclude: Annotated[
        list[str] | None,
        typer.Option("--exclude", help="跳过指定名称或通配符匹配的 skill"),
    ] = None,
    ref: Annotated[
        str | None,
        typer.Option("--ref", help="指定 Git 分支、标签或 commit"),
    ] = None,
    agent: Annotated[
        list[str] | None,
        typer.Option(
            "-a",
            "--agent",
            help="要链接到的 agent：auto / all / none / claude-code / opencode 等，可重复",
        ),
    ] = None,
    list_only: Annotated[
        bool,
        typer.Option("-l", "--list", help="只列出来源中可用的 skills，不安装"),
    ] = False,
    all_flag: Annotated[
        bool,
        typer.Option("--all", help="安装来源中的全部 skills（等同于 --skill '*'）"),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="覆盖已存在的同名 skill，并更新冲突的软链接"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将安装的 skills，不修改文件"),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option("-y", "--yes", help="自动确认，不进行交互询问"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出结果"),
    ] = False,
) -> None:
    """从 GitHub 仓库、Git 地址或本地目录安装全局 skills。

    默认安装到 [luna.pkg]~/.agents/skills/[/]，并自动链接到当前检测到的 agent 目录
    （Claude Code、OpenCode、Codex 等）；可用 [luna.pkg]--agent[/] 控制链接目标。

    [dim]示例：[/dim]
    [luna.pkg]luna skills add owner/repo[/] — 仓库只有一个 skill 时直接安装，多个时交互选择
    [luna.pkg]luna skills add owner/repo --skill my-skill[/] — 只安装指定 skill
    [luna.pkg]luna skills add owner/repo --all -y[/] — 安装仓库中的全部 skills
    [luna.pkg]luna skills add owner/repo/skills/foo --force[/] — 从子目录安装并覆盖旧版本
    [luna.pkg]luna skills add ./my-skill -a none[/] — 从本地目录安装且不创建 agent 链接
    [luna.pkg]luna skills add owner/repo --list[/] — 只查看仓库中有哪些 skills
    [luna.pkg]luna skills add owner/repo --ref v1.2.0[/] — 安装指定分支 / 标签
    """
    skill = skill or []
    exclude = exclude or []
    if all_flag and skill:
        raise LunaError("--all 和 --skill 不能同时使用。")

    source = parse_source(source, ref=ref)
    agents = parse_agent_selection(agent, default="auto")

    with materialize_source(source, ref=ref) as tree:
        candidates = discover_for_source(source, tree)
        if list_only:
            if not candidates:
                raise LunaError("来源中没有找到任何 SKILL.md。")
            if json_output:
                _echo_json(
                    [
                        {
                            "name": _candidate_label(candidate),
                            "path": candidate.rel_skill_path,
                            "valid": candidate.valid,
                            "description": (
                                candidate.meta.description if candidate.meta else ""
                            ),
                            "error": candidate.error,
                        }
                        for candidate in candidates
                    ]
                )
                return
            console.print(
                f"[luna.brand]来源[/] [luna.pkg]{source.display}[/]"
                f"[luna.desc] 共找到 {len(candidates)} 个 skills[/]"
            )
            _render_candidates(candidates)
            for candidate in candidates:
                if candidate.meta and candidate.meta.warning:
                    warn(f"{candidate.name}：{candidate.meta.warning}")
            info("安装示例：[luna.pkg]luna skills add <来源> --skill <名称>[/]")
            return

        patterns = list(skill)
        if all_flag:
            patterns = ["*"]
        elif not patterns and source.skill_hint:
            patterns = [source.skill_hint]
        explicit_selection = bool(patterns) or bool(exclude)
        selected = select_candidates(candidates, patterns, exclude)
        if not explicit_selection and len(selected) > 1:
            if can_prompt():
                selected = _prompt_select_skills(selected)
            else:
                names = "、".join(candidate.name for candidate in selected[:8])
                if len(selected) > 8:
                    names += " 等"
                raise LunaError(
                    f"来源中共有 {len(selected)} 个 skills（{names}）；"
                    "请用 --skill 选择要安装的 skill，或使用 --all 安装全部。"
                )
        for candidate in selected:
            if candidate.meta and candidate.meta.warning:
                warn(f"{candidate.name}：{candidate.meta.warning}")

        if dry_run:
            previews = [
                plan_install_preview(
                    candidate, source=source, tree=tree, agents=agents
                )
                for candidate in selected
            ]
            if json_output:
                _echo_json([item.to_dict() for item in previews])
            else:
                _render_install_results(previews)
                info("dry-run 模式，没有修改任何文件。")
            return

        yes = auto_confirm(yes)
        names_text = "、".join(candidate.name for candidate in selected)
        _ensure_confirmed(
            f"将安装 {len(selected)} 个 skills（{names_text}）到 {skills_root()}，确认继续？",
            yes=yes,
        )

        results = [
            install_candidate(
                candidate,
                source=source,
                tree=tree,
                agents=agents,
                force=force,
            )
            for candidate in selected
        ]

    if json_output:
        _echo_json([result.to_dict() for result in results])
    else:
        _render_install_results(results)
        installed = sum(1 for item in results if item.status == "installed")
        updated = sum(1 for item in results if item.status == "updated")
        unchanged = sum(1 for item in results if item.status == "unchanged")
        failed = sum(1 for item in results if item.status == "failed")
        parts: list[str] = []
        if installed:
            parts.append(f"安装 {installed} 个")
        if updated:
            parts.append(f"更新 {updated} 个")
        if unchanged:
            parts.append(f"无变化 {unchanged} 个")
        if failed:
            parts.append(f"失败 {failed} 个")
        if parts:
            if failed:
                warn("完成：" + "，".join(parts) + "。")
            else:
                success("完成：" + "，".join(parts) + "。")
        if installed or updated:
            info(f"Skill 目录：{skills_root()}；可用 [luna.pkg]luna skills list[/] 查看。")

    if any(result.status == "failed" for result in results):
        raise typer.Exit(1)


@add_command(skills_app, "remove", ("rm", "uninstall"))
def skills_remove_cmd(
    names: Annotated[
        list[str] | None,
        typer.Argument(help="要移除的 skill 名称；不填时需使用 --all"),
    ] = None,
    all_flag: Annotated[
        bool,
        typer.Option("--all", help="移除全部已安装的全局 skills"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将移除的 skills，不修改文件"),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option("-y", "--yes", help="自动确认，不进行交互询问"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出结果"),
    ] = False,
) -> None:
    """移除全局 skills（同时清理各 agent 的软链接和 lock 记录）。

    [dim]示例：[/dim]
    [luna.pkg]luna skills rm my-skill[/]
    [luna.pkg]luna skills rm a b -y[/]
    [luna.pkg]luna skills rm --all --dry-run[/]
    """
    names = names or []
    if all_flag and names:
        raise LunaError("--all 不能和指定的 skill 名称同时使用。")
    if not all_flag and not names:
        raise LunaError("请指定要移除的 skill 名称，或使用 luna skills rm --all。")

    preview = remove_skills(names, all_flag=all_flag, dry_run=True)
    if not dry_run:
        yes = auto_confirm(yes)
        names_text = "、".join(item.name for item in preview)
        _ensure_confirmed(
            f"将移除 {len(preview)} 个 skills（{names_text}），确认继续？",
            yes=yes,
        )
        results = remove_skills(names, all_flag=all_flag, dry_run=False)
    else:
        results = preview

    if json_output:
        _echo_json([result.to_dict() for result in results])
    else:
        _render_remove_results(results)
        if dry_run:
            info("dry-run 模式，没有修改任何文件。")
        else:
            success(f"已移除 {len(results)} 个 skills。")
    if any(result.status == "failed" for result in results):
        raise typer.Exit(1)


@add_command(skills_app, "update", ("upgrade", "up"))
def skills_update_cmd(
    names: Annotated[
        list[str] | None,
        typer.Argument(help="要更新的 skill 名称；不填则更新全部有来源记录的 skills"),
    ] = None,
    check: Annotated[
        bool,
        typer.Option("--check", help="只检查是否有更新，不实际安装"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将更新的内容，不修改文件"),
    ] = False,
    yes: Annotated[
        bool,
        typer.Option("-y", "--yes", help="自动确认，不进行交互询问"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出结果"),
    ] = False,
) -> None:
    """从记录的上游来源更新已安装的全局 skills。

    根据 ~/.agents/.skill-lock.json 中的来源信息检查上游更新（兼容 skills CLI），
    同一个仓库的多个 skills 只会查询 / 克隆一次。

    [dim]示例：[/dim]
    [luna.pkg]luna skills update[/] — 更新全部
    [luna.pkg]luna skills update my-skill[/] — 只更新指定 skill
    [luna.pkg]luna skills update --check[/] — 只查看哪些有更新
    [luna.pkg]luna skills update --dry-run[/] — 预览更新
    """
    lock = load_lock()
    if not lock.skills:
        if json_output:
            _echo_json([])
        else:
            info("还没有通过 luna skills 安装并记录来源的 skills，无需更新。")
        return

    target_names = resolve_update_names(lock, names)
    apply = not check and not dry_run
    if apply:
        yes = auto_confirm(yes)
        names_text = "、".join(target_names[:8]) + (" 等" if len(target_names) > 8 else "")
        _ensure_confirmed(
            f"将检查并更新 {len(target_names)} 个 skills（{names_text}），确认继续？",
            yes=yes,
        )

    results = update_skills(names, apply=apply)
    if json_output:
        _echo_json([result.to_dict() for result in results])
    else:
        _render_update_results(results)
        if check or dry_run:
            available = sum(1 for item in results if item.status == "available")
            failed = sum(1 for item in results if item.status == "failed")
            if failed:
                warn(f"检查完成：{available} 个可更新，{failed} 个失败。")
            elif available:
                info(f"检查完成：{available} 个有更新，使用 luna skills update 应用更新。")
            else:
                success("所有 skills 都已经是最新的。")
        else:
            updated = sum(1 for item in results if item.status == "updated")
            failed = sum(1 for item in results if item.status == "failed")
            unchanged = sum(1 for item in results if item.status == "unchanged")
            if failed:
                warn(f"更新完成：更新 {updated} 个，无变化 {unchanged} 个，失败 {failed} 个。")
            elif updated:
                success(f"更新完成：更新 {updated} 个 skills（{unchanged} 个已是最新）。")
            else:
                success("所有 skills 都已经是最新的。")
    if any(result.status == "failed" for result in results):
        raise typer.Exit(1)


@add_command(skills_app, "search", ("s", "find"))
def skills_search_cmd(
    query: Annotated[
        list[str] | None,
        typer.Argument(help="搜索关键词"),
    ] = None,
    local: Annotated[
        bool,
        typer.Option("--local", help="只搜索本地已安装的 skills"),
    ] = False,
    limit: Annotated[
        int,
        typer.Option("-n", "--limit", help="最多显示多少条结果，0 表示不限制"),
    ] = 20,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出结果"),
    ] = False,
) -> None:
    """搜索 skills：默认在 skills.sh 上搜索，--local 只搜索本地已安装的。

    [dim]示例：[/dim]
    [luna.pkg]luna skills search git[/]
    [luna.pkg]luna skills search react --limit 10[/]
    [luna.pkg]luna skills search --local test[/]
    """
    query_text = " ".join(query or []).strip()
    if not query_text:
        raise LunaError("请输入搜索关键词，例如：luna skills search git。")
    if limit < 0:
        raise LunaError("--limit 不能是负数。")

    if local:
        matches = search_local(query_text)
        if limit > 0:
            matches = matches[:limit]
        if json_output:
            _echo_json([skill.to_dict() for skill in matches])
            return
        if not matches:
            info(f"本地已安装的 skills 中没有匹配 {query_text!r} 的结果。")
            return
        render_skills_table(matches)
        return

    try:
        results = search_remote(query_text, limit=limit)
    except LunaError as exc:
        warn(f"{exc}；已切换为本地搜索。")
        matches = search_local(query_text)
        if limit > 0:
            matches = matches[:limit]
        if json_output:
            _echo_json([skill.to_dict() for skill in matches])
            return
        if not matches:
            info(f"本地已安装的 skills 中没有匹配 {query_text!r} 的结果。")
            return
        render_skills_table(matches)
        return

    if json_output:
        _echo_json([item.to_dict() for item in results])
        return
    if not results:
        info(f"skills.sh 上没有找到与 {query_text!r} 匹配的 skills。")
        return

    table = _new_table("NAME", "SOURCE", "INSTALLS")
    for item in results:
        table.add_row(
            Text(item.name, style="luna.pkg"),
            Text(item.source, style="luna.desc"),
            Text(f"{item.installs:,}", style="luna.version"),
        )
    console.print(
        f"[luna.brand]skills.sh 搜索结果[/] [luna.pkg]{query_text}[/]"
        f"[luna.desc] 共 {len(results)} 条[/]"
    )
    console.print(table)
    first = results[0]
    info(f"安装示例：[luna.pkg]{first.install_command}[/]")


@add_command(skills_app, "info", ("show",))
def skills_info_cmd(
    name: Annotated[str, typer.Argument(help="已安装的 skill 名称")],
    json_output: Annotated[
        bool,
        typer.Option("--json", help="以 JSON 输出结果"),
    ] = False,
) -> None:
    """查看已安装 skill 的详细信息。"""
    skill = get_installed(name)
    files = _skill_files(skill.path)
    if json_output:
        payload = skill.to_dict()
        payload["files"] = files
        _echo_json(payload)
        return

    table = Table(show_header=False, box=box.SIMPLE, padding=(0, 1))
    table.add_column(style="luna.label", no_wrap=True)
    table.add_column()

    table.add_row("名称", Text(skill.name, style="luna.pkg"))
    if skill.valid and skill.meta:
        table.add_row("描述", Text(skill.meta.description, style="luna.desc"))
        if skill.meta.version:
            table.add_row("版本", Text(skill.meta.version, style="luna.version"))
        if skill.meta.license:
            table.add_row("协议", Text(skill.meta.license, style="luna.desc"))
        extras = [
            f"{key}={value}"
            for key, value in skill.meta.extra.items()
            if key not in {"author", "tags"}
        ]
        if extras:
            table.add_row("其它字段", Text("、".join(extras[:6]), style="luna.desc"))
    else:
        table.add_row("状态", Text(f"无效：{skill.error}", style="luna.err"))
    table.add_row("路径", Text(str(skill.path), style="luna.accent"))
    if skill.lock is not None:
        source_text = Text(skill.lock.source, style="luna.accent")
        if skill.lock.source_type:
            source_text.append(f"（{skill.lock.source_type}）", style="luna.desc")
        table.add_row("来源", source_text)
        if skill.lock.skill_path:
            table.add_row("来源路径", Text(skill.lock.skill_path, style="luna.desc"))
        if skill.lock.commit:
            table.add_row("Commit", Text(skill.lock.commit, style="luna.version"))
        if skill.lock.ref:
            table.add_row("Ref", Text(skill.lock.ref, style="luna.version"))
        if skill.lock.installed_at:
            table.add_row("安装时间", Text(skill.lock.installed_at, style="luna.desc"))
        if skill.lock.updated_at:
            table.add_row("更新时间", Text(skill.lock.updated_at, style="luna.desc"))
    else:
        table.add_row("来源", Text("未记录（非 luna skills 安装）", style="luna.desc"))
    if skill.linked_agents:
        labels = [
            f"{spec.label}({key})" if (spec := agent_specs().get(key)) else key
            for key in skill.linked_agents
        ]
        table.add_row("已链接 Agent", Text("、".join(labels), style="luna.accent"))
    else:
        table.add_row("已链接 Agent", Text("（无）", style="luna.desc"))
    file_text = Text(", ".join(files[:20]), style="luna.desc")
    if len(files) > 20:
        file_text.append(f" … 共 {len(files)} 个文件", style="luna.muted")
    table.add_row("文件", file_text if files else Text("（空）", style="luna.desc"))

    console.print(f"[luna.brand]{skill.name}[/] [luna.desc]skill 详情[/]")
    console.print(table)


def _resolve_link_targets(names: list[str], all_flag: bool) -> list[str]:
    if all_flag and names:
        raise LunaError("--all 不能和指定的 skill 名称同时使用。")
    if all_flag:
        targets = installed_skill_names()
        if not targets:
            raise LunaError("当前没有已安装的全局 skills。")
        return targets
    if not names:
        raise LunaError("请指定 skill 名称，或使用 --all 操作全部已安装的 skills。")
    for name in names:
        get_installed(name)
    return list(dict.fromkeys(names))


@add_command(skills_app, "link", ())
def skills_link_cmd(
    names: Annotated[
        list[str] | None,
        typer.Argument(help="要链接的 skill 名称；不填时需使用 --all"),
    ] = None,
    all_flag: Annotated[
        bool,
        typer.Option("--all", help="链接全部已安装的 skills"),
    ] = False,
    agent: Annotated[
        list[str] | None,
        typer.Option(
            "-a",
            "--agent",
            help="目标 agent：auto（默认，检测到的 agent）/ all / none / 具体名称，可重复",
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="覆盖指向其它位置的冲突软链接"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将创建的链接，不修改文件"),
    ] = False,
) -> None:
    """把已安装的全局 skills 链接到各 agent 的 skills 目录。

    [dim]示例：[/dim]
    [luna.pkg]luna skills link my-skill[/] — 链接到检测到的 agent
    [luna.pkg]luna skills link --all -a all[/] — 链接全部 skills 到所有已知 agent
    [luna.pkg]luna skills link my-skill -a claude-code -a opencode[/]
    """
    targets = _resolve_link_targets(names or [], all_flag)
    agents = parse_agent_selection(agent, default="auto")
    if not agents:
        info("没有检测到已安装的 agent；可用 --agent all 或指定具体 agent 名称。")
        return

    rows: list[tuple[str, LinkOutcome]] = []
    for name in targets:
        outcomes = link_skill(name, agents, force=force, dry_run=dry_run)
        for outcome in outcomes:
            rows.append((name, outcome))

    interesting = [
        (name, outcome)
        for name, outcome in rows
        if outcome.status not in {"unchanged", "absent"}
    ]
    if not interesting:
        info(f"已处理 {len(rows)} 个链接，全部已是最新。")
        return
    _render_link_outcomes(interesting)
    linked = sum(1 for _, item in rows if item.status == "linked")
    unchanged = sum(1 for _, item in rows if item.status == "unchanged")
    conflicts = sum(
        1 for _, item in rows if item.status in {"conflict", "error"}
    )
    if dry_run:
        info("dry-run 模式，没有修改任何文件。")
    else:
        message = f"链接完成：新建 {linked} 个，已存在 {unchanged} 个"
        if conflicts:
            warn(message + f"，冲突 / 失败 {conflicts} 个。")
        else:
            success(message + "。")
    if any(outcome.status == "error" for _, outcome in rows):
        raise typer.Exit(1)


@add_command(skills_app, "unlink", ())
def skills_unlink_cmd(
    names: Annotated[
        list[str] | None,
        typer.Argument(help="要取消链接的 skill 名称；不填时需使用 --all"),
    ] = None,
    all_flag: Annotated[
        bool,
        typer.Option("--all", help="取消全部已安装 skills 的链接"),
    ] = False,
    agent: Annotated[
        list[str] | None,
        typer.Option(
            "-a",
            "--agent",
            help="目标 agent：all（默认）/ auto / 具体名称，可重复",
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option("--force", help="同时移除指向其它位置的软链接"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将移除的链接，不修改文件"),
    ] = False,
) -> None:
    """移除各 agent 目录中指向全局 skills 的软链接（保留共享目录中的 skill）。

    agent 目录里独立安装的同名 skill 不会被删除。
    """
    targets = _resolve_link_targets(names or [], all_flag)
    agents = parse_agent_selection(agent, default="all")

    rows: list[tuple[str, LinkOutcome]] = []
    for name in targets:
        outcomes = unlink_skill(name, agents, force=force, dry_run=dry_run)
        for outcome in outcomes:
            rows.append((name, outcome))

    interesting = [
        (name, outcome)
        for name, outcome in rows
        if outcome.status not in {"absent", "unchanged"}
    ]
    if not interesting:
        info("没有需要移除的 agent 软链接。")
        return
    _render_link_outcomes(interesting)
    removed = sum(1 for _, item in rows if item.status == "removed")
    if dry_run:
        info("dry-run 模式，没有修改任何文件。")
    else:
        success(f"已移除 {removed} 个软链接（共享目录中的 skill 保留）。")


@add_command(skills_app, "sync", ())
def skills_sync_cmd(
    agent: Annotated[
        list[str] | None,
        typer.Option(
            "-a",
            "--agent",
            help="目标 agent：auto（默认）/ all / 具体名称，可重复",
        ),
    ] = None,
    prune: Annotated[
        bool,
        typer.Option("--prune/--no-prune", help="清理失效的软链接（默认开启）"),
    ] = True,
    force: Annotated[
        bool,
        typer.Option("--force", help="覆盖指向其它位置的冲突软链接"),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="只显示将执行的更改，不修改文件"),
    ] = False,
) -> None:
    """为全部已安装的 skills 补齐 agent 软链接，并清理失效的链接。

    [dim]示例：[/dim]
    [luna.pkg]luna skills sync[/] — 同步到检测到的 agent
    [luna.pkg]luna skills sync -a all[/] — 同步到所有已知 agent
    [luna.pkg]luna skills sync --dry-run[/] — 预览更改
    """
    agents = parse_agent_selection(agent, default="auto")
    if not agents:
        info("没有检测到已安装的 agent；可用 --agent all 同步全部已知 agent。")
        return

    outcomes = sync_links(agents, prune=prune, force=force, dry_run=dry_run)
    interesting = [
        outcome
        for outcome in outcomes
        if outcome.status not in {"unchanged", "absent"}
    ]
    if not interesting:
        info(
            f"所有已安装的 skills 都已正确链接到 {len(agents)} 个 agent，"
            "没有失效链接。"
        )
        return

    rows = [("", outcome) for outcome in interesting]
    _render_link_outcomes(rows)
    linked = sum(1 for item in outcomes if item.status == "linked")
    pruned = sum(1 for item in outcomes if item.status == "pruned")
    conflicts = sum(
        1 for item in outcomes if item.status in {"conflict", "error"}
    )
    if dry_run:
        info("dry-run 模式，没有修改任何文件。")
    else:
        message = f"同步完成：新建 {linked} 个链接，清理 {pruned} 个失效链接"
        if conflicts:
            warn(message + f"，冲突 / 失败 {conflicts} 个。")
        else:
            success(message + "。")
    if any(item.status == "error" for item in outcomes):
        raise typer.Exit(1)


@add_command(skills_app, "init", ())
def skills_init_cmd(
    name: Annotated[str, typer.Argument(help="skill 名称（小写字母、数字和连字符）")],
    description: Annotated[
        str | None,
        typer.Option("-d", "--description", help="写入 SKILL.md 的描述"),
    ] = None,
    project: Annotated[
        bool,
        typer.Option("-p", "--project", help="创建到当前项目的 .agents/skills/ 下"),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="覆盖已存在的 SKILL.md"),
    ] = False,
) -> None:
    """创建一个新的 SKILL.md 模板。

    [dim]示例：[/dim]
    [luna.pkg]luna skills init my-skill[/] — 创建到 ~/.agents/skills/my-skill/
    [luna.pkg]luna skills init my-skill -d "处理某类任务"[/]
    [luna.pkg]luna skills init my-skill --project[/]
    """
    path = init_skill(name, description=description, project=project, force=force)
    success(f"已创建 skill：{path}")
    info("编辑 SKILL.md 后，可用 [luna.pkg]luna skills link <名称>[/] 链接到各 agent。")


@skills_app.command("path")
def skills_path_cmd() -> None:
    """显示全局 skills 目录路径（方便脚本使用）。"""
    typer.echo(str(skills_root()))


def register(app: typer.Typer) -> None:
    """保留与其它命令模块一致的注册接口（skills 是独立命令组）。"""
    app.add_typer(skills_app, name="skills")
