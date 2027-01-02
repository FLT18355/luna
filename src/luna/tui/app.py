"""luna 的交互式 TUI。"""

from __future__ import annotations

import asyncio
import shlex
import shutil
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Input,
    OptionList,
    Static,
    TabbedContent,
    TabPane,
)
from rich.table import Table as RichTable
from rich.text import Text as RichText
from textual.widgets.option_list import Option

from luna.config import load_config, save_config
from luna.errors import LunaError
from luna.ignore import is_ignored
from luna.models import InstallOptions, InstalledPackage, OutdatedPackage, SearchResult
from luna.probe import (
    available_map,
    cached_versions,
    read_outdated_cache,
    write_outdated_cache,
)
from luna.refresh import collect_outdated
from luna.registry import DETECTION_ORDER, all_managers, resolve_manager
from luna.runner import capture, execute
from luna.search import search_all, search_manager


# ---- 常量 / 辅助 ----

GLOBAL_MANAGERS = {"bun", "npm", "pnpm", "yarn", "mise", "uv"}
ALL_MANAGERS = "ALL"

SPINNER_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
STATUS_COLORS = {
    "loading": "#f9e2af",
    "ok": "#a6e3a1",
    "error": "#f38ba8",
    "info": "#89b4fa",
    "muted": "#6c7086",
}

# 切换标签页后把焦点交给对应控件，保证快捷键可用
FOCUS_TARGETS: dict[str, str] = {
    "tab-installed": "#installed-table",
    "tab-outdated": "#outdated-table",
    "tab-search": "#search-input",
    "tab-history": "#history-table",
}

CSS_PATH = "app.tcss"


@dataclass(frozen=True)
class InstalledRow:
    """TUI 里带管理器归属的已安装包（ALL 模式需要区分来源）。"""

    manager: str
    package: InstalledPackage


@dataclass(frozen=True)
class OutdatedRow:
    """TUI 里带管理器归属的可升级包。"""

    manager: str
    package: OutdatedPackage


def _default_global(name: str) -> bool:
    """安装时默认是否勾选「全局」（js 生态的清单本来就是全局包）。"""
    cls = resolve_manager(name)
    return name in GLOBAL_MANAGERS and cls.supports_global


def _installed_scope_global(name: str) -> bool:
    """卸载 / 升级已安装包时是否需要 -g：这些管理器的清单只列全局包。"""
    cls = resolve_manager(name)
    return name in {"bun", "npm", "pnpm", "yarn"} and cls.supports_global


class TopBar(Static):
    def __init__(self, app_ref: "LunaTUI", **kwargs: Any) -> None:
        super().__init__("", **kwargs)
        self._app_ref = app_ref

    def on_mount(self) -> None:
        self.set_interval(30, self.refresh)

    def render(self) -> Any:
        app = self._app_ref
        default = app._default_name or "未设置"
        current = app._current_manager or "—"
        available = sum(1 for path in app._available_map.values() if path)
        total = len(app._available_map) or 1
        left = RichText.assemble(
            ("\uf0b3  ", "#cba6f7"),
            ("luna", "bold #cba6f7"),
            ("  ·  包管理器控制台", "#7f849c"),
        )
        right = RichText.assemble(
            ("当前 ", "#6c7086"),
            (current, "bold #b4befe"),
            ("   默认 ", "#6c7086"),
            (default, "#a6e3a1"),
            ("   可用 ", "#6c7086"),
            (f"{available}/{total}", "#f9e2af"),
            ("   ", "#6c7086"),
            (datetime.now().strftime("%H:%M"), "#6c7086"),
        )
        table = RichTable.grid(expand=True)
        table.add_column()
        table.add_column(justify="right")
        table.add_row(left, right)
        return table


class StatusBar(Static):
    """底部状态栏：左侧显示状态和加载动画，右侧显示快捷键提示。"""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__("", **kwargs)
        self._text = "就绪"
        self._state = "muted"
        self._loading = False
        self._frame = 0
        self._hint = "? 帮助   m 管理器   1-5 标签"

    def on_mount(self) -> None:
        self.set_interval(0.12, self._tick)

    def _tick(self) -> None:
        if self._loading:
            self._frame = (self._frame + 1) % len(SPINNER_FRAMES)
            self.refresh()

    def set_status(self, text: str, *, state: str = "muted", loading: bool = False) -> None:
        self._text = text
        self._state = state
        self._loading = loading
        if not loading:
            self._frame = 0
        self.refresh()

    def set_hint(self, hint: str) -> None:
        if hint != self._hint:
            self._hint = hint
            self.refresh()

    def render(self) -> Any:
        color = STATUS_COLORS.get(self._state, "#6c7086")
        if self._loading:
            glyph = SPINNER_FRAMES[self._frame]
        else:
            glyph = {"ok": "✓", "error": "✗", "info": "·"}.get(self._state, "·")
        left = RichText.assemble((f"{glyph} ", color), (self._text, color))
        right = RichText(self._hint, style="#6c7086")
        table = RichTable.grid(expand=True)
        table.add_column()
        table.add_column(justify="right")
        table.add_row(left, right)
        return table


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [
        Binding("escape", "cancel", "取消", show=False),
        Binding("n", "cancel", "取消", show=False),
        Binding("y", "confirm", "确认", show=False),
    ]

    def __init__(
        self,
        title: str,
        message: str,
        commands: list[Any],
        *,
        danger: bool = False,
        note: str = "",
    ) -> None:
        super().__init__()
        self._title = title
        self._message = message
        self._commands = commands
        self._danger = danger
        self._note = note

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static(self._title, classes="modal-title danger" if self._danger else "modal-title")
            yield Static(self._message, classes="modal-sub")
            if self._commands:
                yield Static("即将执行：", classes="modal-hint")
                with VerticalScroll(classes="modal-command"):
                    text = RichText()
                    for index, command in enumerate(self._commands):
                        if index:
                            text.append("\n")
                        text.append(command.render(), style="#b4befe")
                    yield Static(text, markup=False)
            else:
                yield Static(self._note or "此操作不会调用外部命令。", classes="modal-hint")
            with Horizontal(classes="modal-actions"):
                yield Static("Enter / y 确认   Esc / n 取消", classes="modal-keyhint")
                yield Button("取消", id="confirm-cancel", classes="btn-ghost")
                yield Button("确认", id="confirm-ok", classes="btn-danger" if self._danger else "btn-primary")

    def on_mount(self) -> None:
        target = "#confirm-cancel" if self._danger else "#confirm-ok"
        try:
            self.query_one(target, Button).focus()
        except Exception:
            pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm-ok":
            self.dismiss(True)
        else:
            self.dismiss(False)

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


class InstallModal(ModalScreen[tuple[list[str], InstallOptions] | None]):
    BINDINGS = [Binding("escape", "cancel", "取消", show=False)]

    def __init__(self, manager_name: str, cls: Any, initial_package: str = "") -> None:
        super().__init__()
        self._manager_name = manager_name
        self._cls = cls
        self._initial_package = initial_package

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static(f"\uf0b3  安装包 · {self._manager_name}", classes="modal-title")
            yield Static("输入包名（多个用空格分隔），确认后执行安装命令。", classes="modal-sub")
            yield Input(
                value=self._initial_package,
                placeholder="例如：ripgrep  或  @scope/pkg@1.0.0",
                id="install-packages",
                classes="modal-field",
            )
            with Horizontal(classes="modal-options"):
                if self._cls.supports_global:
                    yield Checkbox("全局（-g）", value=_default_global(self._manager_name), id="install-global")
                if self._cls.supports_dev:
                    yield Checkbox("开发依赖（-D）", value=False, id="install-dev")
                if self._cls.supports_trust:
                    yield Checkbox("信任脚本（--trust）", value=False, id="install-trust")
            yield Static("即将执行：", classes="modal-hint")
            with VerticalScroll(classes="modal-command"):
                yield Static("", id="install-command-hint", markup=False)
            with Horizontal(classes="modal-actions"):
                yield Static("Enter 确认   Tab 切换选项   Esc 取消", classes="modal-keyhint")
                yield Button("取消", id="install-cancel", classes="btn-ghost")
                yield Button("执行安装", id="install-confirm", classes="btn-primary")

    def on_mount(self) -> None:
        self._refresh_hint()
        try:
            self.query_one("#install-confirm", Button).disabled = not bool(self._initial_package.strip())
        except Exception:
            pass
        self.query_one("#install-packages", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "install-packages":
            self._refresh_hint()
            try:
                button = self.query_one("#install-confirm", Button)
                button.disabled = not bool(event.value.strip())
            except Exception:
                pass

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        self._refresh_hint()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "install-packages" and event.value.strip():
            self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "install-confirm":
            self._submit()
        else:
            self.dismiss(None)

    def _packages(self) -> list[str]:
        try:
            value = self.query_one("#install-packages", Input).value
        except Exception:
            return []
        return value.split()

    def _checkbox_value(self, checkbox_id: str) -> bool:
        try:
            return self.query_one(f"#{checkbox_id}", Checkbox).value
        except Exception:
            return False

    def _option_values(self) -> tuple[bool, bool, bool]:
        """读取三个选项；全局安装时自动取消并禁用开发依赖。"""
        global_ = self._checkbox_value("install-global")
        dev = self._checkbox_value("install-dev")
        trust = self._checkbox_value("install-trust")
        if global_:
            dev = False
        try:
            self.query_one("#install-dev", Checkbox).disabled = global_
        except Exception:
            pass
        return global_, dev, trust

    def _refresh_hint(self) -> None:
        packages = self._packages()
        global_, dev, trust = self._option_values()
        opts = InstallOptions(global_=global_, dev=dev, trust=trust, yes=True)
        hint = RichText()
        if not packages:
            hint.append("请输入至少一个包名。", style="#6c7086")
        else:
            try:
                commands = self._cls().install(packages, opts)
            except LunaError as exc:
                hint.append(str(exc), style="#f38ba8")
                commands = []
            if commands:
                for index, command in enumerate(commands):
                    if index:
                        hint.append("\n")
                    hint.append(command.render(), style="#b4befe")
            elif not hint.plain.strip():
                hint.append("（无命令）", style="#6c7086")
        try:
            self.query_one("#install-command-hint", Static).update(hint)
        except Exception:
            pass

    def _submit(self) -> None:
        packages = self._packages()
        if not packages:
            return
        global_, dev, trust = self._option_values()
        opts = InstallOptions(global_=global_, dev=dev, trust=trust, yes=True)
        self.dismiss((packages, opts))

    def action_cancel(self) -> None:
        self.dismiss(None)


class InfoScreen(ModalScreen[None]):
    """在滚动面板里展示包管理器返回的原始包信息。"""

    BINDINGS = [
        Binding("escape", "close", "关闭", show=False),
        Binding("q", "close", "关闭", show=False),
        Binding("i", "close", "关闭", show=False),
    ]

    def __init__(self, title: str, subtitle: str, body: str) -> None:
        super().__init__()
        self._title = title
        self._subtitle = subtitle
        self._body = body

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card info-card"):
            yield Static(self._title, classes="modal-title")
            yield Static(self._subtitle, classes="modal-sub")
            with VerticalScroll(classes="modal-command info-body"):
                yield Static(self._body, markup=False)
            with Horizontal(classes="modal-actions"):
                yield Static("Esc / q / i 关闭", classes="modal-keyhint")
                yield Button("关闭", id="info-close", classes="btn-ghost")

    def on_mount(self) -> None:
        try:
            body = self.query_one(".info-body", VerticalScroll)
            body.can_focus = True
            body.focus()
        except Exception:
            pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class HelpScreen(ModalScreen[None]):
    """快捷键与操作提示。"""

    BINDINGS = [
        Binding("escape", "close", "关闭", show=False),
        Binding("question_mark", "close", "关闭", show=False),
        Binding("q", "close", "关闭", show=False),
        Binding("f1", "close", "关闭", show=False),
    ]

    SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
        (
            "通用",
            [
                ("0", "切换到 ALL，汇总查看全部管理器"),
                ("1 - 5", "切换标签页（已安装 / 可升级 / 搜索 / 概览 / 历史）"),
                ("Tab / Shift+Tab", "在控件间切换焦点"),
                ("m", "把焦点移到左侧管理器列表"),
                ("[ / ]", "在 ALL 和可用管理器之间切换"),
                ("/", "聚焦过滤框（已安装 / 可升级 / 历史）或搜索框"),
                ("r / Shift+R", "刷新当前标签页 / 强制刷新"),
                ("? / F1", "打开本帮助"),
                ("q / Ctrl+Q", "退出 luna TUI"),
            ],
        ),
        (
            "包操作",
            [
                ("i", "安装包（ALL 下用默认管理器；搜索页安装选中结果）"),
                ("x", "卸载选中的包（ALL 下使用该包所属管理器）"),
                ("u", "升级选中的包；在「可升级」页升级当前行"),
                ("v / Enter", "查看选中包或历史命令的详情"),
                ("o", "跳到「可升级」页并检查更新"),
                ("s", "跳到搜索页并聚焦搜索框"),
            ],
        ),
        (
            "列表与对话框",
            [
                ("↑ ↓ / PgUp PgDn", "在列表或帮助内容中滚动"),
                ("Home / End", "跳到列表开头 / 结尾"),
                ("Esc", "清空输入 / 返回列表 / 关闭对话框"),
                ("Enter", "触发聚焦的按钮 / 提交搜索 / 查看详情"),
                ("y / n", "在确认框中确认 / 取消"),
            ],
        ),
    ]

    def compose(self) -> ComposeResult:
        table = RichTable.grid(padding=(0, 2))
        table.add_column(style="bold #cba6f7", no_wrap=True)
        table.add_column(style="#cdd6f4", ratio=1)
        for index, (title, rows) in enumerate(self.SECTIONS):
            if index:
                table.add_row("", "")
            table.add_row(f"\uf0da {title}", "")
            for key, description in rows:
                table.add_row(f"  {key}", description)
        with Vertical(classes="modal-card help-card"):
            yield Static("\uf059  快捷键帮助", classes="modal-title")
            yield Static("在任意页面按 ? 或 F1 再次打开；用 ↑↓ 滚动。", classes="modal-sub")
            with VerticalScroll(classes="modal-command help-body"):
                yield Static(table, markup=False)
            with Horizontal(classes="modal-actions"):
                yield Static("Esc / q / ? / F1 关闭", classes="modal-keyhint")
                yield Button("知道了", id="help-close", classes="btn-primary")

    def on_mount(self) -> None:
        try:
            body = self.query_one(".help-body", VerticalScroll)
            body.can_focus = True
            body.focus()
        except Exception:
            pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class LunaTUI(App[None]):
    CSS_PATH = "app.tcss"
    TITLE = "luna"
    SUB_TITLE = "包管理器控制台"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("q", "quit", "退出", show=True),
        Binding("ctrl+q", "quit", "退出", show=False, priority=True),
        Binding("question_mark", "show_help", "帮助", show=True),
        Binding("f1", "show_help", "帮助", show=False),
        Binding("r", "refresh_current", "刷新", show=True),
        Binding("shift+r", "hard_refresh", "强制刷新", show=False),
        Binding("i", "install", "安装", show=True),
        Binding("v", "view_info", "信息", show=False),
        Binding("x", "uninstall_selected", "卸载", show=True),
        Binding("u", "upgrade_selected", "升级", show=True),
        Binding("o", "check_outdated", "检查更新", show=False),
        Binding("s", "focus_search", "搜索", show=True),
        Binding("slash", "focus_filter", "过滤", show=False),
        Binding("m", "focus_managers", "管理器", show=False),
        Binding("left_square_bracket", "prev_manager", "上一个管理器", show=False),
        Binding("right_square_bracket", "next_manager", "下一个管理器", show=False),
        Binding("escape", "escape", "返回", show=False),
        Binding("0", "select_all_managers", "ALL 全部管理器", show=False),
        Binding("1", "show_tab_installed", "已安装", show=False),
        Binding("2", "show_tab_outdated", "可升级", show=False),
        Binding("3", "show_tab_search", "搜索", show=False),
        Binding("4", "show_tab_overview", "概览", show=False),
        Binding("5", "show_tab_history", "历史", show=False),
    ]

    def __init__(self, initial_manager: str | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.theme = "catppuccin-mocha"
        self._initial_manager = initial_manager
        self._available_map: dict[str, str | None] = {}
        self._versions: dict[str, str | None] = {}
        self._default_name: str | None = None
        self._current_manager: str = ""
        self._installed: list[InstalledRow] = []
        self._installed_visible: list[InstalledRow] = []
        self._outdated_current: list[OutdatedRow] = []
        self._outdated_visible: list[OutdatedRow] = []
        self._search_rows: list[tuple[str, SearchResult]] = []
        self._search_done: bool = False
        self._history_entries: list[Any] = []
        self._history_visible: list[Any] = []
        self._outdated_counts: dict[str, int] = {}
        self._search_scope: str = "current"
        self._active_tab: str = "tab-installed"
        self._installed_load_token: int = 0
        self._outdated_load_token: int = 0
        self._suppress_manager_events: bool = False
        self._focus_request: int = 0
        self._table_signatures: dict[int, tuple[int, ...]] = {}
        self._history_loaded: bool = False
        self._outdated_tab_loaded: bool = False
        self._last_search_query: str = ""

    # ---- 生命周期 ----

    def compose(self) -> ComposeResult:
        yield TopBar(self, id="topbar")
        with Horizontal(id="layout"):
            with Vertical(id="sidebar"):
                yield Static(
                    "\uf0b3  luna  TUI",
                    id="side-brand",
                )
                yield Static("包管理器", classes="section-label")
                yield OptionList(id="manager-list", compact=True)
                yield Static("", id="side-summary", classes="side-summary")
                yield Static("Enter 选择 · m 聚焦\n[ ] 切换 · 0 ALL · ? 帮助", id="side-hint", classes="side-hint", markup=False)
            with Vertical(id="main"):
                with TabbedContent(initial="tab-installed", id="tabs"):
                    with TabPane("已安装", id="tab-installed"):
                        with Vertical(classes="pane"):
                            with Horizontal(classes="pane-header"):
                                yield Static("\uf03a  已安装的包", classes="pane-title")
                                yield Static("0", id="installed-count", classes="pill")
                            with Horizontal(classes="toolbar"):
                                yield Input(placeholder="过滤已安装的包…（/）", id="installed-filter")
                                yield Button("刷新", id="btn-refresh-installed", classes="btn-ghost")
                            with Vertical(classes="table-wrap"):
                                yield DataTable(id="installed-table", cursor_type="row", zebra_stripes=True)
                                yield Static("", id="installed-empty", classes="empty-state")
                            with Horizontal(classes="actionbar"):
                                yield Button("安装包", id="btn-install", classes="btn-primary")
                                yield Button("卸载选中", id="btn-uninstall", classes="btn-danger", disabled=True)
                                yield Button("升级选中", id="btn-upgrade", classes="btn-ghost", disabled=True)
                                yield Button("查看信息", id="btn-info", classes="btn-ghost", disabled=True)
                                yield Static("选择一个包查看操作。", id="installed-detail", classes="detail-line")
                    with TabPane("可升级", id="tab-outdated"):
                        with Vertical(classes="pane"):
                            with Horizontal(classes="pane-header"):
                                yield Static("\uf0e7  可升级的包", classes="pane-title")
                                yield Static("0", id="outdated-count", classes="pill")
                            with Horizontal(classes="toolbar"):
                                yield Button("检查更新", id="btn-check-outdated", classes="btn-primary")
                                yield Button("升级选中", id="btn-outdated-upgrade", classes="btn-ghost", disabled=True)
                                yield Button("升级全部", id="btn-outdated-upgrade-all", classes="btn-ghost", disabled=True)
                                yield Input(placeholder="过滤可升级的包…", id="outdated-filter")
                            with Vertical(classes="table-wrap"):
                                yield DataTable(id="outdated-table", cursor_type="row", zebra_stripes=True)
                                yield Static("", id="outdated-empty", classes="empty-state")
                            yield Static("按「检查更新」获取可升级包。", id="outdated-detail", classes="detail-line")
                    with TabPane("搜索", id="tab-search"):
                        with Vertical(classes="pane"):
                            with Horizontal(classes="pane-header"):
                                yield Static("\uf002  搜索包", classes="pane-title")
                                yield Static("0", id="search-count", classes="pill")
                            with Horizontal(classes="toolbar"):
                                yield Input(placeholder="输入关键词，按回车搜索…", id="search-input")
                                yield Button("搜索", id="btn-search", classes="btn-primary", disabled=True)
                                yield Button("范围：当前管理器", id="btn-search-scope", classes="btn-ghost")
                            with Vertical(classes="table-wrap"):
                                yield DataTable(id="search-table", cursor_type="row", zebra_stripes=True)
                                yield Static("", id="search-empty", classes="empty-state")
                            with Horizontal(classes="actionbar"):
                                yield Button("安装选中", id="btn-search-install", classes="btn-primary", disabled=True)
                                yield Button("查看信息", id="btn-search-info", classes="btn-ghost", disabled=True)
                                yield Static("搜索结果会缓存，安装前会再次确认。", id="search-detail", classes="detail-line")
                    with TabPane("概览", id="tab-overview"):
                        with Vertical(classes="pane"):
                            with Horizontal(classes="pane-header"):
                                yield Static("\uf013  管理器概览", classes="pane-title")
                            yield Static("", id="overview-header")
                            with VerticalScroll(id="overview-scroll"):
                                yield Static("", id="overview-body")
                            with Horizontal(classes="actionbar"):
                                yield Button("设为默认", id="btn-overview-default", classes="btn-primary")
                                yield Button("刷新索引", id="btn-overview-update", classes="btn-ghost")
                                yield Button("清理缓存", id="btn-overview-cache-clean", classes="btn-ghost")
                                yield Button("升级全部", id="btn-overview-upgrade-all", classes="btn-ghost")
                    with TabPane("历史", id="tab-history"):
                        with Vertical(classes="pane"):
                            with Horizontal(classes="pane-header"):
                                yield Static("\uf1da  操作历史", classes="pane-title")
                                yield Static("0", id="history-count", classes="pill")
                            with Horizontal(classes="toolbar"):
                                yield Input(placeholder="过滤历史命令…", id="history-filter")
                                yield Button("刷新", id="btn-refresh-history", classes="btn-ghost")
                                yield Button("清空历史", id="btn-clear-history", classes="btn-danger", disabled=True)
                            with Vertical(classes="table-wrap"):
                                yield DataTable(id="history-table", cursor_type="row", zebra_stripes=True)
                                yield Static("", id="history-empty", classes="empty-state")
                            yield Static("仅记录实际执行过的底层命令。", id="history-detail", classes="detail-line")
        yield StatusBar(id="statusbar", classes="statusbar")
        yield Footer(show_command_palette=False, compact=True)

    def on_mount(self) -> None:
        self.run_worker(self._bootstrap(), exclusive=True, group="boot")

    async def _bootstrap(self) -> None:
        try:
            self._available_map = await asyncio.to_thread(available_map, refresh=False)
            classes = [cls for cls in all_managers() if self._available_map.get(cls.name)]
            self._versions = await asyncio.to_thread(cached_versions, classes, refresh=False)
            from luna.registry import resolve_default

            try:
                self._default_name = resolve_default()
            except LunaError:
                self._default_name = None
            if not self._available_map.get(self._default_name or ""):
                self._default_name = None
            if self._default_name is None:
                for name in DETECTION_ORDER:
                    if self._available_map.get(name):
                        self._default_name = name
                        break
            # 可升级包缓存计数
            cached = read_outdated_cache()
            if cached is not None:
                _, managers = cached
                rules = load_config().outdated_ignore
                for name, items in managers.items():
                    count = sum(1 for item in items if not is_ignored(name, item.name, rules))
                    if count:
                        self._outdated_counts[name] = count
            # 初始管理器
            if self._initial_manager and self._available_map.get(self._initial_manager):
                self._current_manager = self._initial_manager
            elif self._default_name:
                self._current_manager = self._default_name
            else:
                for name in DETECTION_ORDER:
                    if self._available_map.get(name):
                        self._current_manager = name
                        break
            if not self._current_manager and all_managers():
                self._current_manager = all_managers()[0].name
            self._refresh_sidebar()
            self._refresh_topbar()
            self._refresh_search_scope()
            self._refresh_overview()
            loaded = await self._load_installed(self._current_manager, announce=False)
            self._render_outdated_table()
            self._render_search_table()
            self._refresh_action_buttons()
            self._refresh_status_hint()
            if loaded:
                self._set_status("就绪", ok=True)
        except Exception as exc:
            self._set_status(f"初始化失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)

    # ---- 状态 / 刷新 ----

    def _pane_width(self) -> int:
        """表格可用宽度：屏幕宽度减去侧栏、内边距和边框。"""
        return max(44, self.size.width - 36 - 8)

    @staticmethod
    def _cell(text: str, width: int, style: str = "", *, bold: bool = False) -> RichText:
        """生成带样式并按列宽裁剪的表格单元格。"""
        value = RichText(text, style=style)
        if bold:
            value.stylize("bold")
        value.truncate(max(1, width - 1), overflow="ellipsis")
        return value

    def _ensure_columns(self, table: DataTable, widths: list[tuple[str, int]]) -> None:
        """列宽随窗口宽度变化时重建列，避免出现横向滚动条。"""
        signature = tuple(width for _, width in widths)
        stored = self._table_signatures.get(id(table))
        if stored == signature and table.columns:
            return
        table.clear(columns=True)
        for column, width in widths:
            table.add_column(column, width=width)
        self._table_signatures[id(table)] = signature

    def _set_empty(
        self,
        empty_id: str,
        icon: str,
        title: str | None,
        hint: str = "",
    ) -> None:
        """在空表格上覆盖一层居中的提示；title 为 None 时隐藏。"""
        try:
            widget = self.query_one(f"#{empty_id}", Static)
        except Exception:
            return
        if not title:
            widget.remove_class("visible")
            return
        text = RichText(justify="center")
        lines = [(icon, "#45475a"), (title, "#bac2de")]
        if hint:
            lines.append((hint, "#6c7086"))
        for index, (line, style) in enumerate(lines):
            if index:
                text.append("\n")
            text.append(line, style=style)
        widget.update(text)
        widget.add_class("visible")

    def _set_status(self, text: str, *, loading: bool = False, ok: bool = False, error: bool = False) -> None:
        if loading:
            state = "loading"
        elif ok:
            state = "ok"
        elif error:
            state = "error"
        else:
            state = "info"
        try:
            self.query_one("#statusbar", StatusBar).set_status(text, state=state, loading=loading)
        except Exception:
            pass

    def _refresh_topbar(self) -> None:
        try:
            self.query_one("#topbar", TopBar).refresh()
        except Exception:
            pass

    def _set_button_disabled(self, selector: str, disabled: bool) -> None:
        try:
            button = self.query_one(selector, Button)
        except Exception:
            return
        if button.disabled != disabled:
            button.disabled = disabled

    def _manager_available(self, name: str | None) -> bool:
        return bool(name and name != ALL_MANAGERS and self._available_map.get(name))

    def _supports(self, name: str | None, action: str) -> bool:
        """指定管理器当前是否可用并支持某项能力。"""
        if not self._manager_available(name):
            return False
        try:
            return resolve_manager(str(name)).supports(action)
        except LunaError:
            return False

    def _refresh_search_scope(self) -> None:
        """ALL 模式下搜索固定为全部管理器，其它模式下跟随切换按钮。"""
        try:
            button = self.query_one("#btn-search-scope", Button)
        except Exception:
            return
        if self._current_manager == ALL_MANAGERS:
            button.label = "范围：全部管理器"
            button.disabled = True
        else:
            button.disabled = False
            button.label = "范围：全部管理器" if self._search_scope == "all" else "范围：当前管理器"

    def _refresh_action_buttons(self) -> None:
        """根据当前管理器能力和选中项刷新按钮可用状态。"""
        manager = self._current_manager
        all_mode = manager == ALL_MANAGERS
        available = self._manager_available(manager)
        active = available and not all_mode

        selected = self._selected_installed()
        install_target = self._default_name if all_mode else manager
        self._set_button_disabled("#btn-install", not self._supports(install_target, "install"))
        self._set_button_disabled(
            "#btn-uninstall",
            not (selected is not None and self._supports(selected.manager, "uninstall")),
        )
        self._set_button_disabled(
            "#btn-upgrade",
            not (selected is not None and self._supports(selected.manager, "upgrade")),
        )
        self._set_button_disabled(
            "#btn-info",
            not (selected is not None and self._supports(selected.manager, "info")),
        )

        outdated = self._selected_outdated()
        if all_mode:
            can_check = any(
                self._available_map.get(cls.name) and cls.supports("outdated")
                for cls in all_managers()
            )
            can_upgrade_any = any(
                self._supports(row.manager, "upgrade") for row in self._outdated_current
            )
        else:
            can_check = self._supports(manager, "outdated")
            can_upgrade_any = active and self._supports(manager, "upgrade")
        self._set_button_disabled("#btn-check-outdated", not can_check)
        self._set_button_disabled(
            "#btn-outdated-upgrade",
            not (outdated is not None and self._supports(outdated.manager, "upgrade")),
        )
        self._set_button_disabled(
            "#btn-outdated-upgrade-all",
            not (bool(self._outdated_current) and can_upgrade_any),
        )

        search_row = self._selected_search()
        self._set_button_disabled("#btn-search-install", search_row is None)
        self._set_button_disabled("#btn-search-info", search_row is None)

        if all_mode:
            self._set_button_disabled("#btn-overview-default", True)
            self._set_button_disabled("#btn-overview-update", True)
            self._set_button_disabled("#btn-overview-cache-clean", True)
            self._set_button_disabled("#btn-overview-upgrade-all", True)
        else:
            default = self._default_name == manager
            self._set_button_disabled("#btn-overview-default", not available or default)
            self._set_button_disabled("#btn-overview-update", not self._supports(manager, "update"))
            self._set_button_disabled("#btn-overview-cache-clean", not self._supports(manager, "cache_clean"))
            self._set_button_disabled("#btn-overview-upgrade-all", not self._supports(manager, "upgrade"))

        self._set_button_disabled("#btn-clear-history", not bool(self._history_entries))

    def _refresh_sidebar(self) -> None:
        try:
            option_list = self.query_one("#manager-list", OptionList)
        except Exception:
            return

        self._suppress_manager_events = True
        options: list[Option] = []
        available_names = [name for name in DETECTION_ORDER if self._available_map.get(name)]
        unavailable_names = [cls.name for cls in all_managers() if not self._available_map.get(cls.name)]
        all_item = RichText()
        all_item.append("\uf00a ", style="#cba6f7")
        all_item.append("ALL", style="bold #f5c2e7")
        all_item.append("  全部管理器", style="#7f849c")
        total_outdated = sum(self._outdated_counts.values())
        if total_outdated:
            all_item.append(f"  {total_outdated}↑", style="#f9e2af")
        options.append(Option(all_item, id=ALL_MANAGERS))
        for name in available_names + unavailable_names:
            available = bool(self._available_map.get(name))
            item = RichText()
            item.append("\uf0b3 " if available else "\uf05e ", style="#cba6f7" if available else "#585b70")
            item.append(name, style="bold #cdd6f4" if available else "#6c7086")
            if available and name == self._default_name:
                item.append("  默认", style="bold #f9e2af")
            if self._outdated_counts.get(name):
                item.append(f"  {self._outdated_counts[name]}↑", style="#f9e2af")
            options.append(Option(item, id=name))
        option_list.set_options(options)
        # 恢复高亮
        for index, option in enumerate(option_list.options):
            if option.id == self._current_manager:
                option_list.highlighted = index
                break
        self._suppress_manager_events = False
        try:
            available_count = len(available_names)
            total = len(self._available_map) or len(all_managers())
            self.query_one("#side-summary", Static).update(
                f"可用 {available_count} / {total}    默认 {self._default_name or '—'}"
            )
        except Exception:
            pass

    def _refresh_overview_all(self) -> None:
        classes = sorted(
            all_managers(),
            key=lambda cls: (
                DETECTION_ORDER.index(cls.name) if cls.name in DETECTION_ORDER else len(DETECTION_ORDER),
                cls.name,
            ),
        )
        available_count = sum(1 for cls in classes if self._available_map.get(cls.name))
        header = RichText()
        header.append("\uf00a  ", style="#cba6f7")
        header.append("ALL", style="bold #f5c2e7")
        header.append("  全部管理器", style="#b4befe")
        header.append(f"  可用 {available_count}/{len(classes)}", style="#f9e2af")
        header.append(f"  默认 {self._default_name or '—'}", style="#a6e3a1")
        try:
            self.query_one("#overview-header", Static).update(header)
        except Exception:
            pass

        table = RichTable.grid(padding=(0, 1))
        table.add_column("管理器", style="#cba6f7", no_wrap=True)
        table.add_column("状态", no_wrap=True)
        table.add_column("版本", style="#94e2d5", no_wrap=True)
        table.add_column("可升级", justify="right", no_wrap=True)
        table.add_column("说明", ratio=1)
        for cls in classes:
            available = bool(self._available_map.get(cls.name))
            name_text = RichText(cls.name, style="bold #cdd6f4" if available else "#6c7086")
            if available and cls.name == self._default_name:
                name_text.append("  默认", style="#f9e2af")
            status = RichText("可用" if available else "未安装", style="#a6e3a1" if available else "#585b70")
            version = (self._versions.get(cls.name) or "—") if available else "—"
            outdated_count = self._outdated_counts.get(cls.name, 0) if available else 0
            outdated_text = RichText(str(outdated_count), style="#f9e2af") if outdated_count else RichText("—", style="#6c7086")
            table.add_row(
                name_text,
                status,
                RichText(version, style="#94e2d5" if available else "#585b70"),
                outdated_text,
                RichText(cls.summary, style="#9399b2" if available else "#6c7086"),
            )
        table.add_row("", "", "", "", RichText("选择左侧单个管理器可查看详情和执行操作。", style="#6c7086"))
        try:
            self.query_one("#overview-body", Static).update(table)
        except Exception:
            pass
        self._refresh_action_buttons()

    def _refresh_overview(self) -> None:
        if not self._current_manager:
            return
        if self._current_manager == ALL_MANAGERS:
            self._refresh_overview_all()
            return
        try:
            cls = resolve_manager(self._current_manager)
        except LunaError:
            return
        available = bool(self._available_map.get(self._current_manager))
        version = self._versions.get(self._current_manager) if available else None
        default = self._default_name == self._current_manager

        header = RichText()
        header.append("\uf013  ", style="#cba6f7")
        header.append(self._current_manager, style="bold #cba6f7")
        header.append(f"  {version or '—'}", style="#94e2d5")
        if not available:
            header.append("  未安装", style="#f38ba8")
        elif default:
            header.append("  默认", style="#f9e2af")
        else:
            header.append("  可用", style="#a6e3a1")
        header.append(f"  ·  {cls.summary}", style="#9399b2")
        try:
            self.query_one("#overview-header", Static).update(header)
        except Exception:
            pass

        table = RichTable.grid(padding=(0, 1))
        table.add_column(width=18, style="#cba6f7", no_wrap=True)
        table.add_column(ratio=1)
        table.add_row("可执行文件", RichText(cls.executable, style="#94e2d5"))
        path = shutil.which(cls.executable) or "（未找到）"
        table.add_row("路径", RichText(path, style="#b4befe" if shutil.which(cls.executable) else "#f38ba8"))
        table.add_row("分类", RichText(" / ".join(cls.categories) if cls.categories else "—"))
        capabilities = "、".join(
            label
            for action, label in {
                "install": "安装",
                "uninstall": "卸载",
                "search": "搜索",
                "update": "刷新索引",
                "upgrade": "升级",
                "list": "列出已安装",
                "info": "包信息",
                "cache_clean": "清理缓存",
                "outdated": "检查更新",
            }.items()
            if cls.supports(action)
        )
        table.add_row("支持操作", RichText(capabilities or "—", style="#a6e3a1" if capabilities else "#6c7086"))
        features: list[str] = []
        if cls.requires_root:
            features.append("需要 root")
        if cls.supports_global:
            features.append("全局安装（-g）")
        if cls.supports_dev:
            features.append("开发依赖（-D）")
        if cls.supports_trust:
            features.append("信任脚本（--trust）")
        table.add_row("特性", RichText(" · ".join(features) if features else "无", style="#f9e2af"))
        if cls.supports("cache_clean"):
            try:
                clean = "、".join(command.render() for command in cls().cache_clean()) or "—"
            except LunaError:
                clean = "—"
            table.add_row("缓存清理", RichText(clean, style="#b4befe" if clean != "—" else "#6c7086"))
        else:
            table.add_row("缓存清理", RichText("无内置清理命令", style="#6c7086"))
        table.add_row("简介", RichText(cls.summary, style="#9399b2"))
        try:
            self.query_one("#overview-body", Static).update(table)
        except Exception:
            pass
        self._refresh_action_buttons()

    # ---- 数据加载 ----

    async def _load_installed(self, name: str, *, announce: bool = True) -> bool:
        self._installed_load_token += 1
        token = self._installed_load_token
        if name == ALL_MANAGERS:
            classes = sorted(
                (
                    cls
                    for cls in all_managers()
                    if self._available_map.get(cls.name) and cls.supports("list")
                ),
                key=lambda cls: (
                    DETECTION_ORDER.index(cls.name)
                    if cls.name in DETECTION_ORDER
                    else len(DETECTION_ORDER),
                    cls.name,
                ),
            )
            if not classes:
                if token != self._installed_load_token or self._current_manager != name:
                    return False
                self._installed = []
                self._installed_visible = []
                self._render_installed_table()
                self._set_empty(
                    "installed-empty",
                    "\uf05e",
                    "没有可列出已安装包的管理器",
                    "请先安装至少一个可用的包管理器",
                )
                self._set_status("没有可列出已安装包的管理器", error=True)
                return False
            if announce:
                self._set_status("正在读取全部管理器的已安装包…", loading=True)
            try:
                self.query_one("#installed-count", Static).update("…")
            except Exception:
                pass

            async def load_one(cls: Any) -> tuple[str, list[InstalledPackage], str | None]:
                try:
                    packages = await asyncio.to_thread(cls().list_installed)
                    return cls.name, packages, None
                except Exception as exc:  # noqa: BLE001 - 单个管理器失败不影响其它管理器
                    return cls.name, [], str(exc)

            results = await asyncio.gather(*(load_one(cls) for cls in classes))
            if token != self._installed_load_token or self._current_manager != name:
                return False
            rows: list[InstalledRow] = []
            failures: list[tuple[str, str]] = []
            for manager_name, packages, failure in results:
                if failure is not None:
                    failures.append((manager_name, failure))
                    continue
                rows.extend(InstalledRow(manager_name, package) for package in packages)
            rows.sort(key=lambda row: (row.package.name.lower(), row.manager))
            self._installed = rows
            self._render_installed_table()
            if announce:
                if failures:
                    failed_names = "、".join(manager_name for manager_name, _ in failures)
                    self._set_status(
                        f"ALL：{len(rows)} 个已安装包（{failed_names} 读取失败）",
                        error=True,
                    )
                else:
                    self._set_status(f"ALL：{len(rows)} 个已安装包", ok=True)
            return True

        try:
            cls = resolve_manager(name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return False
        if not self._available_map.get(name):
            if token != self._installed_load_token or self._current_manager != name:
                return False
            self._installed = []
            self._installed_visible = []
            self._render_installed_table()
            self._set_empty(
                "installed-empty",
                "\uf05e",
                f"未检测到 {name}",
                f"找不到命令 {cls.executable}，请先安装它",
            )
            self._set_status(f"未检测到 {name}（找不到命令 {cls.executable}）", error=True)
            return False
        if not cls.supports("list"):
            if token != self._installed_load_token or self._current_manager != name:
                return False
            self._installed = []
            self._installed_visible = []
            self._render_installed_table()
            self._set_empty("installed-empty", "\uf05e", f"{name} 不支持列出已安装的包")
            self._set_status(f"{name} 不支持列出已安装的包", error=True)
            return False
        if announce:
            self._set_status(f"正在读取 {name} 的已安装包…", loading=True)
        try:
            self.query_one("#installed-count", Static).update("…")
        except Exception:
            pass
        try:
            packages = await asyncio.to_thread(cls().list_installed)
        except Exception as exc:
            if token != self._installed_load_token or self._current_manager != name:
                return False
            self._installed = []
            self._installed_visible = []
            self._render_installed_table()
            self._set_empty("installed-empty", "\uf071", "读取已安装包失败", str(exc))
            self._set_status(f"读取失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return False
        if token != self._installed_load_token or self._current_manager != name:
            return False
        self._installed = [
            InstalledRow(name, package)
            for package in sorted(packages, key=lambda item: item.name.lower())
        ]
        self._render_installed_table()
        if announce:
            self._set_status(f"{name}：{len(packages)} 个已安装包", ok=True)
        return True

    def _render_installed_table(self) -> None:
        try:
            table = self.query_one("#installed-table", DataTable)
        except Exception:
            return
        pane = self._pane_width()
        all_mode = self._current_manager == ALL_MANAGERS
        if all_mode:
            name_w, manager_w, version_w = 27, 10, 14
            extra_w = max(10, pane - name_w - manager_w - version_w - 8)
            self._ensure_columns(
                table,
                [
                    ("包名", name_w),
                    ("管理器", manager_w),
                    ("版本", version_w),
                    ("备注", extra_w),
                ],
            )
        else:
            name_w, version_w = 32, 16
            extra_w = max(10, pane - name_w - version_w - 6)
            self._ensure_columns(
                table,
                [("包名", name_w), ("版本", version_w), ("备注", extra_w)],
            )
        query = ""
        try:
            query = self.query_one("#installed-filter", Input).value.strip()
        except Exception:
            query = ""
        previous = self._selected_installed()
        previous_key = (previous.manager, previous.package.name) if previous is not None else None
        lower_query = query.lower()
        visible: list[InstalledRow] = []
        for row in self._installed:
            package = row.package
            haystack = f"{row.manager} {package.name} {package.version} {package.extra}".lower()
            if not lower_query or lower_query in haystack:
                visible.append(row)
        self._installed_visible = visible
        table.clear()
        for row in visible:
            package = row.package
            if all_mode:
                table.add_row(
                    self._cell(package.name, name_w, "#f5c2e7", bold=True),
                    self._cell(row.manager, manager_w, "#cba6f7"),
                    self._cell(package.version or "—", version_w, "#94e2d5"),
                    self._cell(package.extra or "—", extra_w, "#7f849c"),
                )
            else:
                table.add_row(
                    self._cell(package.name, name_w, "#f5c2e7", bold=True),
                    self._cell(package.version or "—", version_w, "#94e2d5"),
                    self._cell(package.extra or "—", extra_w, "#7f849c"),
                )
        try:
            self.query_one("#installed-count", Static).update(f"{len(visible)}/{len(self._installed)}")
        except Exception:
            pass
        if not self._installed:
            if all_mode:
                self._set_empty("installed-empty", "\uf0b3", "还没有读取到已安装的包", "按 i 安装，或按 s 搜索包")
            else:
                self._set_empty("installed-empty", "\uf0b3", "还没有已安装的包", "按 i 安装，或按 s 搜索包")
        elif not visible:
            self._set_empty("installed-empty", "\uf002", f"没有匹配「{query}」的包", "按 Esc 清空过滤条件")
        else:
            self._set_empty("installed-empty", "\uf0b3", None)
        if visible:
            target = 0
            if previous_key is not None:
                for index, row in enumerate(visible):
                    if (row.manager, row.package.name) == previous_key:
                        target = index
                        break
            try:
                table.move_cursor(row=target, animate=False)
            except Exception:
                pass
        self._update_installed_detail()

    def _update_installed_detail(self) -> None:
        try:
            detail = self.query_one("#installed-detail", Static)
        except Exception:
            return
        row = self._selected_installed()
        if row is None:
            if not self._installed:
                detail.update(RichText("还没有已安装的包，按 i 安装。", style="#6c7086"))
            elif self._installed_visible:
                detail.update(RichText("选择一个包，按 x 卸载、u 升级、v 查看信息。", style="#6c7086"))
            else:
                detail.update(RichText("没有匹配过滤条件的包，按 Esc 清空过滤。", style="#6c7086"))
        else:
            package = row.package
            text = RichText()
            if self._current_manager == ALL_MANAGERS:
                text.append(f"[{row.manager}] ", style="#cba6f7")
            text.append(package.name, style="bold #f5c2e7")
            text.append("  ")
            text.append(package.version or "—", style="#94e2d5")
            if package.extra:
                text.append("  ")
                text.append(package.extra, style="#7f849c")
            detail.update(text)
        self._refresh_action_buttons()

    def _selected_installed(self) -> InstalledRow | None:
        try:
            table = self.query_one("#installed-table", DataTable)
        except Exception:
            return None
        if table.row_count == 0:
            return None
        row = table.cursor_row
        if row < 0 or row >= len(self._installed_visible):
            return None
        return self._installed_visible[row]

    def _selected_installed(self) -> InstalledPackage | None:
        try:
            table = self.query_one("#installed-table", DataTable)
        except Exception:
            return None
        if table.row_count == 0:
            return None
        row = table.cursor_row
        if row < 0 or row >= len(self._installed_visible):
            return None
        return self._installed_visible[row]

    def _show_cached_outdated(self, name: str) -> bool:
        """用缓存填充可升级表格，返回是否有对应管理器的缓存结果。"""
        cached = read_outdated_cache()
        if cached is None:
            return False
        _, managers = cached
        rules = load_config().outdated_ignore
        if name == ALL_MANAGERS:
            if not managers:
                return False
            rows = [
                OutdatedRow(manager_name, item)
                for manager_name, items in managers.items()
                for item in items
                if not is_ignored(manager_name, item.name, rules)
            ]
            rows.sort(key=lambda row: (row.package.name.lower(), row.manager))
            self._outdated_current = rows
            self._render_outdated_table()
            return True
        if name not in managers:
            return False
        self._outdated_current = [
            OutdatedRow(name, item)
            for item in managers[name]
            if not is_ignored(name, item.name, rules)
        ]
        self._render_outdated_table()
        return True

    async def _check_outdated(self, name: str) -> None:
        """实时检查指定管理器（或全部管理器）的可升级包并写入缓存。"""
        if name != self._current_manager:
            return
        if name == ALL_MANAGERS:
            await self._check_outdated_all()
            return
        self._outdated_load_token += 1
        token = self._outdated_load_token
        try:
            cls = resolve_manager(name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not self._available_map.get(name):
            self._outdated_current = []
            self._render_outdated_table()
            self._set_empty(
                "outdated-empty",
                "\uf05e",
                f"未检测到 {name}",
                f"找不到命令 {cls.executable}，请先安装它",
            )
            self._set_status(f"未检测到 {name}（找不到命令 {cls.executable}）", error=True)
            return
        if not cls.supports("outdated"):
            if token == self._outdated_load_token and self._current_manager == name:
                self._outdated_current = []
                self._render_outdated_table()
                self._set_empty("outdated-empty", "\uf05e", f"{name} 不支持检查更新")
            self._set_status(f"{name} 不支持检查可升级的包", error=True)
            return

        # 先展示缓存（如果还没展示过），让界面立刻有内容
        had_cache = self._show_cached_outdated(name)
        if not had_cache:
            self._outdated_current = []
            self._render_outdated_table()
            self._set_empty(
                "outdated-empty",
                "\uf0e7",
                f"正在检查 {name} 的可升级包…",
                "稍等，结果会自动刷新",
            )
            self._set_status(f"正在检查 {name} 的可升级包…", loading=True)
        else:
            self._set_status(f"正在检查 {name} 的可升级包（当前显示缓存）…", loading=True)
        self._refresh_sidebar()

        try:
            results, failures = await asyncio.to_thread(collect_outdated, [cls])
        except Exception as exc:  # noqa: BLE001 - 检查失败只提示，不影响界面
            if token == self._outdated_load_token and self._current_manager == name:
                if not had_cache:
                    self._set_empty("outdated-empty", "\uf071", "检查可升级包失败", str(exc))
                self._set_status(f"检查失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return
        if token != self._outdated_load_token or self._current_manager != name:
            return

        if name in results:
            rules = load_config().outdated_ignore
            self._outdated_current = [
                OutdatedRow(name, item)
                for item in results[name]
                if not is_ignored(name, item.name, rules)
            ]
            self._outdated_counts[name] = len(self._outdated_current)
            self._render_outdated_table()
            try:
                await asyncio.to_thread(write_outdated_cache, results, merge=True)
            except Exception:  # noqa: BLE001 - 缓存写入失败不影响结果展示
                pass
            self._refresh_sidebar()

        if name in failures:
            if name not in results and not self._outdated_current:
                self._set_empty("outdated-empty", "\uf071", "检查可升级包失败", failures[name])
            self._set_status(f"{name} 检查失败：{failures[name]}", error=True)
            self.notify(failures[name], severity="warning", timeout=6)
            return
        self._set_status(f"{name}：{len(self._outdated_current)} 个可升级包", ok=True)

    async def _check_outdated_all(self) -> None:
        """检查全部可用且支持更新检查的管理器。"""
        self._outdated_load_token += 1
        token = self._outdated_load_token
        classes = sorted(
            (
                cls
                for cls in all_managers()
                if self._available_map.get(cls.name) and cls.supports("outdated")
            ),
            key=lambda cls: (
                DETECTION_ORDER.index(cls.name)
                if cls.name in DETECTION_ORDER
                else len(DETECTION_ORDER),
                cls.name,
            ),
        )
        if not classes:
            self._outdated_current = []
            self._render_outdated_table()
            self._set_empty(
                "outdated-empty",
                "\uf05e",
                "没有支持检查更新的管理器",
                "请先安装一个支持「检查更新」的包管理器",
            )
            self._set_status("没有支持检查更新的管理器", error=True)
            return

        had_cache = self._show_cached_outdated(ALL_MANAGERS)
        if not had_cache:
            self._outdated_current = []
            self._render_outdated_table()
            self._set_empty(
                "outdated-empty",
                "\uf0e7",
                f"正在检查 {len(classes)} 个管理器的可升级包…",
                "稍等，结果会自动刷新",
            )
            self._set_status("正在检查全部管理器的可升级包…", loading=True)
        else:
            self._set_status("正在检查全部管理器的可升级包（当前显示缓存）…", loading=True)
        self._refresh_sidebar()

        try:
            results, failures = await asyncio.to_thread(collect_outdated, classes)
        except Exception as exc:  # noqa: BLE001 - 检查失败只提示，不影响界面
            if token == self._outdated_load_token and self._current_manager == ALL_MANAGERS:
                if not had_cache:
                    self._set_empty("outdated-empty", "\uf071", "检查可升级包失败", str(exc))
                self._set_status(f"检查失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return
        if token != self._outdated_load_token or self._current_manager != ALL_MANAGERS:
            return

        rules = load_config().outdated_ignore
        rows: list[OutdatedRow] = []
        for manager_name, items in results.items():
            filtered = [item for item in items if not is_ignored(manager_name, item.name, rules)]
            self._outdated_counts[manager_name] = len(filtered)
            rows.extend(OutdatedRow(manager_name, item) for item in filtered)
        rows.sort(key=lambda row: (row.package.name.lower(), row.manager))
        self._outdated_current = rows
        self._render_outdated_table()
        if results:
            try:
                await asyncio.to_thread(write_outdated_cache, results, merge=True)
            except Exception:  # noqa: BLE001 - 缓存写入失败不影响结果展示
                pass
        self._refresh_sidebar()

        if failures:
            failed_names = "、".join(sorted(failures))
            if not results and not rows:
                first = next(iter(failures.values()))
                self._set_empty("outdated-empty", "\uf071", "检查可升级包失败", first)
            self._set_status(
                f"ALL：{len(rows)} 个可升级包（{failed_names} 检查失败）",
                error=True,
            )
            return
        self._set_status(f"ALL：{len(rows)} 个可升级包", ok=True)

    async def _open_outdated_tab(self) -> None:
        """打开可升级标签页：先显示缓存，再实时检查一次。"""
        if self._outdated_tab_loaded:
            return
        self._outdated_tab_loaded = True
        self._show_cached_outdated(self._current_manager)
        await self._check_outdated(self._current_manager)

    def _render_outdated_table(self) -> None:
        try:
            table = self.query_one("#outdated-table", DataTable)
        except Exception:
            return
        pane = self._pane_width()
        name_w, version_w, manager_w = 26, 13, 10
        extra_w = max(10, pane - name_w - version_w * 2 - manager_w - 10)
        self._ensure_columns(
            table,
            [
                ("包名", name_w),
                ("当前版本", version_w),
                ("最新版本", version_w),
                ("备注", extra_w),
                ("管理器", manager_w),
            ],
        )
        query = ""
        try:
            query = self.query_one("#outdated-filter", Input).value.strip()
        except Exception:
            query = ""
        previous = self._selected_outdated()
        previous_key = (previous.manager, previous.package.name) if previous is not None else None
        lower_query = query.lower()
        visible = [
            row
            for row in self._outdated_current
            if not lower_query
            or lower_query
            in f"{row.manager} {row.package.name} {row.package.current} {row.package.latest} {row.package.extra}".lower()
        ]
        self._outdated_visible = visible
        table.clear()
        for row in visible:
            item = row.package
            table.add_row(
                self._cell(item.name, name_w, "#f5c2e7", bold=True),
                self._cell(item.current or "—", version_w, "#f9e2af"),
                self._cell(item.latest or "—", version_w, "#a6e3a1"),
                self._cell(item.extra or "—", extra_w, "#7f849c"),
                self._cell(row.manager, manager_w, "#cba6f7"),
            )
        total = len(self._outdated_current)
        count_text = f"{len(visible)}/{total}" if query else str(total)
        try:
            self.query_one("#outdated-count", Static).update(count_text)
        except Exception:
            pass
        if not self._outdated_current:
            self._set_empty("outdated-empty", "\uf0e7", "暂无可升级的包", "按 o 或「检查更新」开始检查")
        elif not visible:
            self._set_empty("outdated-empty", "\uf002", f"没有匹配「{query}」的包", "按 Esc 清空过滤条件")
        else:
            self._set_empty("outdated-empty", "\uf0e7", None)
        if visible:
            target = 0
            if previous_key is not None:
                for index, row in enumerate(visible):
                    if (row.manager, row.package.name) == previous_key:
                        target = index
                        break
            try:
                table.move_cursor(row=target, animate=False)
            except Exception:
                pass
        self._update_outdated_detail()

    def _update_outdated_detail(self) -> None:
        try:
            detail = self.query_one("#outdated-detail", Static)
        except Exception:
            return
        row = self._selected_outdated()
        if row is None:
            if not self._outdated_current:
                detail.update(RichText("暂无可升级的包，按 o 检查更新。", style="#6c7086"))
            elif self._outdated_visible:
                detail.update(RichText("选择一个包，按 u 升级、x 卸载、v 查看信息。", style="#6c7086"))
            else:
                detail.update(RichText("没有匹配过滤条件的包，按 Esc 清空过滤。", style="#6c7086"))
        else:
            item = row.package
            text = RichText()
            if self._current_manager == ALL_MANAGERS:
                text.append(f"[{row.manager}] ", style="#cba6f7")
            text.append(item.name, style="bold #f5c2e7")
            text.append("  ")
            text.append(item.current or "—", style="#f9e2af")
            text.append(" → ", style="#6c7086")
            text.append(item.latest or "—", style="#a6e3a1")
            if item.extra:
                text.append("  ")
                text.append(item.extra, style="#7f849c")
            detail.update(text)
        self._refresh_action_buttons()

    def _selected_outdated(self) -> OutdatedRow | None:
        try:
            table = self.query_one("#outdated-table", DataTable)
        except Exception:
            return None
        if table.row_count == 0:
            return None
        row = table.cursor_row
        if row < 0 or row >= len(self._outdated_visible):
            return None
        return self._outdated_visible[row]

    async def _do_search(self, query: str, scope: str, *, force: bool = False) -> None:
        query = query.strip()
        if not query:
            self._set_status("请输入搜索关键词。", error=True)
            return
        if self._current_manager == ALL_MANAGERS:
            scope = "all"
        self._last_search_query = query
        config = load_config()
        self._set_status(f"正在搜索 {query}…", loading=True)
        try:
            if scope == "current":
                cls = resolve_manager(self._current_manager)
                if not cls.supports("search"):
                    self._set_status(f"{self._current_manager} 不支持搜索", error=True)
                    self.notify(f"{self._current_manager} 不支持搜索", severity="warning", timeout=4)
                    return
                outcomes = [
                    search_manager(cls.name, query, refresh=force, ttl=config.search_cache_ttl)
                ]
            else:
                outcomes = search_all(query, refresh=force, config=config)
                if not outcomes:
                    self._set_status("没有可用的、支持搜索的包管理器。", error=True)
                    self.notify("没有可用的、支持搜索的包管理器。", severity="warning", timeout=4)
                    return
        except Exception as exc:
            self._set_status(f"搜索失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return
        failures = [outcome for outcome in outcomes if outcome.error]
        for outcome in failures:
            self.notify(f"{outcome.manager} 搜索失败：{outcome.error}", severity="warning", timeout=4)
        succeeded = [outcome for outcome in outcomes if not outcome.error]
        if not succeeded:
            self._search_done = True
            self._set_status("所有管理器都搜索失败了。", error=True)
            return
        rows: list[tuple[str, SearchResult]] = []
        for outcome in succeeded:
            for result in outcome.results:
                rows.append((outcome.manager, result))
        self._search_rows = rows
        self._search_done = True
        self._render_search_table()
        cached_note = "（来自缓存）" if all(outcome.cached for outcome in succeeded) else ""
        self._set_status(f"搜索完成：{len(rows)} 条结果{cached_note}", ok=True)

    def _render_search_table(self) -> None:
        try:
            table = self.query_one("#search-table", DataTable)
        except Exception:
            return
        pane = self._pane_width()
        name_w, version_w, source_w, manager_w = 28, 13, 12, 10
        description_w = max(12, pane - name_w - version_w - source_w - manager_w - 10)
        self._ensure_columns(
            table,
            [
                ("包名", name_w),
                ("版本", version_w),
                ("来源", source_w),
                ("描述", description_w),
                ("管理器", manager_w),
            ],
        )
        table.clear()
        for manager_name, result in self._search_rows:
            table.add_row(
                self._cell(result.name, name_w, "#f5c2e7", bold=True),
                self._cell(result.version or "—", version_w, "#94e2d5"),
                self._cell(result.source or manager_name, source_w, "#89b4fa"),
                self._cell(result.description or "—", description_w, "#9399b2"),
                self._cell(manager_name, manager_w, "#cba6f7"),
            )
        try:
            self.query_one("#search-count", Static).update(str(len(self._search_rows)))
        except Exception:
            pass
        if self._search_rows:
            self._set_empty("search-empty", "\uf002", None)
            try:
                table.move_cursor(row=0, animate=False)
            except Exception:
                pass
        elif self._search_done:
            self._set_empty("search-empty", "\uf002", "没有找到匹配的包", "换个关键词，或切换搜索范围试试")
        else:
            self._set_empty("search-empty", "\uf002", "还没有搜索结果", "输入关键词后按回车开始搜索")
        self._update_search_detail()

    def _update_search_detail(self) -> None:
        try:
            detail = self.query_one("#search-detail", Static)
        except Exception:
            return
        selected = self._selected_search()
        if selected is None:
            if self._search_rows:
                detail.update(RichText("选择一个结果，按「安装选中」或 i 安装。", style="#6c7086"))
            elif self._search_done:
                detail.update(RichText("没有找到匹配的包，换个关键词试试。", style="#6c7086"))
            else:
                detail.update(RichText("搜索结果会缓存，安装前会再次确认。", style="#6c7086"))
        else:
            manager_name, result = selected
            text = RichText.assemble(
                (result.name, "bold #f5c2e7"),
                ("  ", ""),
                (result.version or "—", "#94e2d5"),
            )
            if result.description:
                text.append("  ")
                text.append(result.description, style="#9399b2")
            text.append(f"  ·  {manager_name}", style="#cba6f7")
            detail.update(text)
        self._refresh_action_buttons()

    def _selected_search(self) -> tuple[str, SearchResult] | None:
        try:
            table = self.query_one("#search-table", DataTable)
        except Exception:
            return None
        if table.row_count == 0:
            return None
        row = table.cursor_row
        if row < 0 or row >= len(self._search_rows):
            return None
        return self._search_rows[row]

    async def _load_history(self) -> None:
        from luna.history import read_history

        try:
            entries = await asyncio.to_thread(read_history)
        except Exception as exc:
            self._set_status(f"读取历史失败：{exc}", error=True)
            return
        self._history_entries = list(reversed(entries[-500:]))
        self._render_history_table()
        self._history_loaded = True
        self._set_status(f"已加载 {len(self._history_entries)} 条历史记录", ok=True)

    def _render_history_table(self) -> None:
        try:
            table = self.query_one("#history-table", DataTable)
        except Exception:
            return
        pane = self._pane_width()
        time_w = 21
        command_w = max(20, pane - time_w - 4)
        self._ensure_columns(table, [("时间", time_w), ("命令", command_w)])
        query = ""
        try:
            query = self.query_one("#history-filter", Input).value.strip()
        except Exception:
            query = ""
        previous = self._selected_history()
        previous_key = (previous.time, tuple(previous.argv)) if previous is not None else None
        lower_query = query.lower()
        visible: list[Any] = []
        for entry in self._history_entries:
            command = shlex.join(entry.argv)
            if not lower_query or lower_query in command.lower() or lower_query in entry.when.lower():
                visible.append(entry)
        self._history_visible = visible
        table.clear()
        for entry in visible:
            table.add_row(
                self._cell(entry.when, time_w, "#7f849c"),
                self._cell(shlex.join(entry.argv), command_w, "#b4befe"),
            )
        total = len(self._history_entries)
        count_text = f"{len(visible)}/{total}" if query else str(total)
        try:
            self.query_one("#history-count", Static).update(count_text)
        except Exception:
            pass
        if not self._history_entries:
            self._set_empty("history-empty", "\uf1da", "还没有操作历史", "执行安装、升级等操作后会记录在这里")
        elif not visible:
            self._set_empty("history-empty", "\uf002", f"没有匹配「{query}」的命令", "按 Esc 清空过滤条件")
        else:
            self._set_empty("history-empty", "\uf1da", None)
        if visible:
            target = 0
            if previous_key is not None:
                for index, entry in enumerate(visible):
                    if (entry.time, tuple(entry.argv)) == previous_key:
                        target = index
                        break
            try:
                table.move_cursor(row=target, animate=False)
            except Exception:
                pass
        self._update_history_detail()

    def _selected_history(self) -> Any | None:
        try:
            table = self.query_one("#history-table", DataTable)
        except Exception:
            return None
        if table.row_count == 0:
            return None
        row = table.cursor_row
        if row < 0 or row >= len(self._history_visible):
            return None
        return self._history_visible[row]

    def _update_history_detail(self) -> None:
        try:
            detail = self.query_one("#history-detail", Static)
        except Exception:
            return
        entry = self._selected_history()
        if entry is None:
            if self._history_entries:
                detail.update(RichText("选择一个条目查看完整命令，按 v 或回车弹出详情。", style="#6c7086"))
            else:
                detail.update(RichText("仅记录实际执行过的底层命令。", style="#6c7086"))
        else:
            text = RichText.assemble(
                (entry.when, "#7f849c"),
                ("  ", ""),
                (shlex.join(entry.argv), "#b4befe"),
            )
            detail.update(text)
        self._refresh_action_buttons()

    def _focus_target(self, tab_id: str) -> str:
        if tab_id == "tab-overview":
            for selector in (
                "#btn-overview-default",
                "#btn-overview-update",
                "#btn-overview-cache-clean",
                "#btn-overview-upgrade-all",
            ):
                try:
                    button = self.query_one(selector, Button)
                except Exception:
                    continue
                if not button.disabled:
                    return selector
            return "#overview-scroll"
        return FOCUS_TARGETS.get(tab_id, "")

    def _table_for_tab(self, tab_id: str) -> str:
        return {
            "tab-installed": "#installed-table",
            "tab-outdated": "#outdated-table",
            "tab-search": "#search-table",
            "tab-history": "#history-table",
        }.get(tab_id, "")

    def _refresh_status_hint(self) -> None:
        hints = {
            "tab-installed": "? 帮助   / 过滤   m 管理器",
            "tab-outdated": "? 帮助   / 过滤   o 检查",
            "tab-search": "? 帮助   切换范围   m 管理器",
            "tab-overview": "? 帮助   m 管理器",
            "tab-history": "? 帮助   / 过滤   r 刷新",
        }
        try:
            self.query_one("#statusbar", StatusBar).set_hint(hints.get(self._active_tab, "? 帮助"))
        except Exception:
            pass

    # ---- 事件处理 ----

    @on(OptionList.OptionSelected)
    def on_manager_selected(self, event: OptionList.OptionSelected) -> None:
        if self._suppress_manager_events:
            return
        if not event.option_id:
            return
        if event.option_id != self._current_manager:
            self.run_worker(self._switch_manager(event.option_id), exclusive=True, group="switch")

    async def _switch_manager(self, name: str) -> None:
        if name == self._current_manager:
            return
        self._current_manager = name
        self._installed = []
        self._installed_visible = []
        self._outdated_current = []
        self._outdated_visible = []
        self._render_installed_table()
        self._render_outdated_table()
        target_label = "全部管理器" if name == ALL_MANAGERS else name
        self._set_empty("installed-empty", "\uf0b3", f"正在读取 {target_label} 的已安装包…")
        try:
            self.query_one("#installed-count", Static).update("…")
        except Exception:
            pass
        self._refresh_overview()
        self._refresh_topbar()
        self._refresh_sidebar()
        self._refresh_search_scope()
        self._outdated_tab_loaded = False
        self._set_status(f"正在读取 {target_label} 的已安装包…", loading=True)
        loaded = await self._load_installed(self._current_manager, announce=False)
        if self._active_tab == "tab-outdated":
            self.run_worker(self._open_outdated_tab(), exclusive=True, group="outdated")
        if self._active_tab == "tab-search" and self._last_search_query:
            scope = "all" if self._current_manager == ALL_MANAGERS else self._search_scope
            self.run_worker(
                self._do_search(self._last_search_query, scope),
                exclusive=True,
                group="search",
            )
        if loaded:
            self._set_status(f"已切换到 {target_label}", ok=True)
        self._refresh_action_buttons()

    def on_resize(self) -> None:
        self._render_installed_table()
        self._render_outdated_table()
        self._render_search_table()
        self._render_history_table()

    @on(TabbedContent.TabActivated)
    def on_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        pane = event.pane
        if pane is None or pane.id is None:
            return
        # 切换动画期间可能收到过时的激活消息，只处理当前真正的标签页
        if pane.id != event.tabbed_content.active:
            return
        self._active_tab = pane.id
        self._refresh_status_hint()
        self._focus_selector(self._focus_target(pane.id))

        if pane.id == "tab-outdated":
            self.run_worker(self._open_outdated_tab(), exclusive=True, group="outdated")
        elif pane.id == "tab-history" and not self._history_loaded:
            self.run_worker(self._load_history(), exclusive=True, group="history")
        self._refresh_action_buttons()

    def _focus_selector(self, selector: str, attempts: int = 8) -> None:
        """把焦点交给目标控件；新面板还没显示出来时稍后重试。"""
        if not selector:
            return
        self._focus_request += 1
        request = self._focus_request

        def _focus(remaining: int) -> None:
            if request != self._focus_request:
                return
            try:
                widget = self.query_one(selector)
                widget.focus()
            except Exception:
                return
            if remaining > 0 and self.focused is not widget:
                self.set_timer(0.03, lambda: _focus(remaining - 1))

        self.call_later(_focus, attempts)

    @on(DataTable.RowHighlighted)
    def on_table_highlighted(self, event: DataTable.RowHighlighted) -> None:
        table_id = event.data_table.id
        if table_id == "installed-table":
            self._update_installed_detail()
        elif table_id == "outdated-table":
            self._update_outdated_detail()
        elif table_id == "search-table":
            self._update_search_detail()
        elif table_id == "history-table":
            self._update_history_detail()

    @on(DataTable.RowSelected)
    def on_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """在任意列表上按回车查看选中项的详情。"""
        if event.data_table.id in {
            "installed-table",
            "outdated-table",
            "search-table",
            "history-table",
        }:
            self.action_view_info()

    @on(Input.Changed)
    def on_input_changed(self, event: Input.Changed) -> None:
        input_id = event.input.id
        if input_id == "installed-filter":
            self._render_installed_table()
        elif input_id == "outdated-filter":
            self._render_outdated_table()
        elif input_id == "history-filter":
            self._render_history_table()
        elif input_id == "search-input":
            self._set_button_disabled("#btn-search", not bool(event.value.strip()))

    @on(Input.Submitted)
    def on_input_submitted(self, event: Input.Submitted) -> None:
        input_id = event.input.id
        if input_id == "search-input":
            self.run_worker(
                self._do_search(event.value, self._search_scope),
                exclusive=True,
                group="search",
            )
        elif input_id in {"installed-filter", "outdated-filter", "history-filter"}:
            target = {
                "installed-filter": "#installed-table",
                "outdated-filter": "#outdated-table",
                "history-filter": "#history-table",
            }[input_id]
            self._focus_selector(target)

    @on(Button.Pressed)
    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "btn-refresh-installed":
            self.run_worker(self._load_installed(self._current_manager, announce=True), exclusive=True, group="installed")
        elif button_id == "btn-install":
            self.action_install()
        elif button_id == "btn-uninstall":
            self.action_uninstall_selected()
        elif button_id == "btn-upgrade":
            self.action_upgrade_selected()
        elif button_id == "btn-info":
            self.action_view_info()
        elif button_id == "btn-search-info":
            selected = self._selected_search()
            if selected is None:
                self._set_status("请先选择一个搜索结果。", error=True)
            else:
                self._open_info(selected[0], selected[1].name)
        elif button_id == "btn-check-outdated":
            self.run_worker(
                self._check_outdated(self._current_manager),
                exclusive=True,
                group="outdated",
            )
        elif button_id == "btn-outdated-upgrade":
            self._upgrade_outdated_selected()
        elif button_id == "btn-outdated-upgrade-all":
            self._upgrade_all_outdated()
        elif button_id == "btn-search":
            try:
                query = self.query_one("#search-input", Input).value
            except Exception:
                query = ""
            self.run_worker(self._do_search(query, self._search_scope), exclusive=True, group="search")
        elif button_id == "btn-search-scope":
            self._toggle_search_scope()
        elif button_id == "btn-search-install":
            self._install_from_search()
        elif button_id == "btn-refresh-history":
            self.run_worker(self._load_history(), exclusive=True, group="history")
        elif button_id == "btn-clear-history":
            self._clear_history()
        elif button_id == "btn-overview-default":
            self._set_default_current()
        elif button_id == "btn-overview-update":
            self._run_manager_action("刷新索引", lambda cls: cls().update(), reload_installed=True)
        elif button_id == "btn-overview-cache-clean":
            self._run_manager_action("清理缓存", lambda cls: cls().cache_clean(), reload_installed=False)
        elif button_id == "btn-overview-upgrade-all":
            self._overview_upgrade_all()

    def _toggle_search_scope(self) -> None:
        if self._current_manager == ALL_MANAGERS:
            self._set_status("ALL 模式固定搜索全部管理器。", error=True)
            return
        if self._search_scope == "current":
            self._search_scope = "all"
        else:
            self._search_scope = "current"
        self._refresh_search_scope()
        if self._last_search_query:
            self.run_worker(
                self._do_search(self._last_search_query, self._search_scope),
                exclusive=True,
                group="search",
            )

    # ---- 操作 ----

    def action_show_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_select_all_managers(self) -> None:
        if self._current_manager == ALL_MANAGERS:
            return
        self.run_worker(self._switch_manager(ALL_MANAGERS), exclusive=True, group="switch")

    def action_focus_managers(self) -> None:
        self._focus_selector("#manager-list")
        self._set_status("用 ↑↓ 或 Enter 选择管理器，[ / ] 快速切换，0 查看全部")

    def action_focus_filter(self) -> None:
        selectors = {
            "tab-installed": "#installed-filter",
            "tab-outdated": "#outdated-filter",
            "tab-search": "#search-input",
            "tab-history": "#history-filter",
        }
        selector = selectors.get(self._active_tab)
        if not selector:
            self._set_status("当前页面没有过滤框。", error=True)
            return
        self._focus_selector(selector)

    def action_escape(self) -> None:
        focused = self.focused
        if isinstance(focused, Input):
            if focused.value:
                focused.value = ""
                return
            target = self._table_for_tab(self._active_tab) or "#manager-list"
            self._focus_selector(target)
            return
        if focused is not None and focused.id == "manager-list":
            target = self._table_for_tab(self._active_tab) or "#installed-table"
            self._focus_selector(target)
            return
        target = self._table_for_tab(self._active_tab)
        if target:
            self._focus_selector(target)

    def action_prev_manager(self) -> None:
        self._cycle_manager(-1)

    def action_next_manager(self) -> None:
        self._cycle_manager(1)

    def _cycle_manager(self, step: int) -> None:
        available_names = [name for name in DETECTION_ORDER if self._available_map.get(name)]
        if not available_names:
            available_names = [cls.name for cls in all_managers()]
        if not available_names:
            return
        names = [ALL_MANAGERS, *available_names]
        try:
            index = names.index(self._current_manager)
        except ValueError:
            index = -1 if step > 0 else 0
        name = names[(index + step) % len(names)]
        if name == self._current_manager:
            return
        self.run_worker(self._switch_manager(name), exclusive=True, group="switch")

    def action_refresh_current(self) -> None:
        self._refresh_current(force=False)

    def action_hard_refresh(self) -> None:
        self._refresh_current(force=True)

    def _refresh_current(self, *, force: bool) -> None:
        if self._active_tab == "tab-installed":
            self.run_worker(self._load_installed(self._current_manager, announce=True), exclusive=True, group="installed")
        elif self._active_tab == "tab-outdated":
            self.run_worker(
                self._check_outdated(self._current_manager),
                exclusive=True,
                group="outdated",
            )
        elif self._active_tab == "tab-search":
            if self._last_search_query:
                self.run_worker(
                    self._do_search(self._last_search_query, self._search_scope, force=force),
                    exclusive=True,
                    group="search",
                )
            else:
                self._set_status("还没有搜索关键词，先输入关键词再按回车。", error=True)
        elif self._active_tab == "tab-history":
            self.run_worker(self._load_history(), exclusive=True, group="history")
        elif self._active_tab == "tab-overview":
            self._refresh_overview()
            self._set_status("已刷新概览", ok=True)

    def action_install(self) -> None:
        if self._active_tab == "tab-search" and self._selected_search() is not None:
            self._install_from_search()
            return
        if not self._current_manager:
            self._set_status("请先选择一个管理器。", error=True)
            return
        manager_name = self._default_name if self._current_manager == ALL_MANAGERS else self._current_manager
        if not manager_name or not self._available_map.get(manager_name):
            self._set_status("ALL 模式下没有可用的默认管理器，请先切换到一个具体管理器。", error=True)
            self.notify("ALL 模式下没有可用的默认管理器", severity="warning", timeout=4)
            return
        try:
            cls = resolve_manager(manager_name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("install"):
            self._set_status(f"{manager_name} 不支持安装", error=True)
            self.notify(f"{manager_name} 不支持安装", severity="warning", timeout=4)
            return
        self.push_screen(
            InstallModal(manager_name, cls),
            lambda result: self._on_install_result(manager_name, result),
        )

    def _on_install_result(self, manager_name: str, result: tuple[list[str], InstallOptions] | None) -> None:
        if not result:
            return
        packages, opts = result
        try:
            cls = resolve_manager(manager_name)
            commands = cls().install(packages, opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return
        self._run_commands(
            commands,
            f"安装 {', '.join(packages)}",
            reload_installed=self._current_manager in {manager_name, ALL_MANAGERS},
            reload_outdated=False,
        )

    def action_uninstall_selected(self) -> None:
        package_name: str | None = None
        manager_name: str | None = None
        if self._active_tab == "tab-outdated":
            row = self._selected_outdated()
            if row is not None:
                manager_name = row.manager
                package_name = row.package.name
        elif self._active_tab == "tab-installed":
            row = self._selected_installed()
            if row is not None:
                manager_name = row.manager
                package_name = row.package.name
        else:
            self._set_status("请在「已安装」或「可升级」页选择要卸载的包。", error=True)
            return
        if package_name is None or manager_name is None:
            self._set_status("请先选择一个要卸载的包。", error=True)
            return
        try:
            cls = resolve_manager(manager_name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("uninstall"):
            self._set_status(f"{manager_name} 不支持卸载", error=True)
            self.notify(f"{manager_name} 不支持卸载", severity="warning", timeout=4)
            return
        opts = InstallOptions(global_=_installed_scope_global(manager_name), yes=True)
        try:
            commands = cls().uninstall([package_name], opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "确认卸载",
                f"从 {manager_name} 卸载 {package_name} ？",
                commands,
                danger=True,
            ),
            lambda ok: ok and self._run_commands(
                commands, f"卸载 {package_name}", reload_installed=True, reload_outdated=True
            ),
        )

    def action_upgrade_selected(self) -> None:
        if self._active_tab == "tab-outdated":
            self._upgrade_outdated_selected()
            return
        if self._active_tab != "tab-installed":
            self._set_status("请在「已安装」或「可升级」页选择要升级的包。", error=True)
            return
        row = self._selected_installed()
        if row is None:
            self._set_status("请先选择一个已安装的包。", error=True)
            return
        manager_name = row.manager
        package = row.package
        try:
            cls = resolve_manager(manager_name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("upgrade"):
            self._set_status(f"{manager_name} 不支持升级", error=True)
            self.notify(f"{manager_name} 不支持升级", severity="warning", timeout=4)
            return
        opts = InstallOptions(global_=_installed_scope_global(manager_name), yes=True)
        try:
            commands = cls().upgrade([package.name], opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "确认升级",
                f"升级 {manager_name} 的 {package.name} ？",
                commands,
            ),
            lambda ok: ok and self._run_commands(
                commands, f"升级 {package.name}", reload_installed=True, reload_outdated=True
            ),
        )

    def action_check_outdated(self) -> None:
        if not self._current_manager:
            self._set_status("请先选择一个管理器。", error=True)
            return
        if self._active_tab != "tab-outdated":
            self._outdated_tab_loaded = True
            self._show_tab("tab-outdated")
        self.run_worker(
            self._check_outdated(self._current_manager),
            exclusive=True,
            group="outdated",
        )

    def _show_tab(self, tab_id: str) -> None:
        try:
            self.query_one("#tabs", TabbedContent).active = tab_id
        except Exception:
            pass

    def action_show_tab_installed(self) -> None:
        self._show_tab("tab-installed")

    def action_show_tab_outdated(self) -> None:
        self._show_tab("tab-outdated")

    def action_show_tab_search(self) -> None:
        self._show_tab("tab-search")

    def action_show_tab_overview(self) -> None:
        self._show_tab("tab-overview")

    def action_show_tab_history(self) -> None:
        self._show_tab("tab-history")

    def action_view_info(self) -> None:
        if self._active_tab == "tab-search":
            selected = self._selected_search()
            if selected is None:
                self._set_status("请先选择一个搜索结果。", error=True)
                return
            self._open_info(selected[0], selected[1].name)
            return
        if self._active_tab == "tab-outdated":
            row = self._selected_outdated()
            if row is None:
                self._set_status("请先选择一个可升级的包。", error=True)
                return
            self._open_info(row.manager, row.package.name)
            return
        if self._active_tab == "tab-history":
            entry = self._selected_history()
            if entry is None:
                self._set_status("请先选择一条历史记录。", error=True)
                return
            self.push_screen(InfoScreen("历史命令", entry.when, shlex.join(entry.argv)))
            return
        if self._active_tab == "tab-installed":
            row = self._selected_installed()
            if row is None:
                self._set_status("请先选择一个已安装的包。", error=True)
                return
            self._open_info(row.manager, row.package.name)
            return
        self._set_status("当前页面没有可查看详情的条目。", error=True)

    def _open_info(self, manager_name: str, package_name: str) -> None:
        try:
            cls = resolve_manager(manager_name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("info"):
            self._set_status(f"{manager_name} 不支持查看包信息", error=True)
            self.notify(f"{manager_name} 不支持查看包信息", severity="warning", timeout=4)
            return
        self.run_worker(
            self._load_info(manager_name, package_name),
            exclusive=True,
            group="info",
        )

    async def _load_info(self, manager_name: str, package_name: str) -> None:
        try:
            cls = resolve_manager(manager_name)
            commands = cls().info([package_name])
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not commands:
            self._set_status("没有可执行的信息查询命令。", error=True)
            return
        self._set_status(f"正在读取 {package_name} 的信息…", loading=True)
        chunks: list[str] = []
        for command in commands:
            argv = command.display_argv()
            chunks.append(f"$ {command.render()}")
            try:
                completed = await asyncio.to_thread(capture, argv, c_locale=False)
            except Exception as exc:  # noqa: BLE001 - 把任何异常显示在面板里
                chunks.append(f"（执行失败：{exc}）")
                continue
            output = (completed.stdout or "").strip()
            error_text = (completed.stderr or "").strip()
            if output:
                chunks.append(output)
            if error_text:
                chunks.append(error_text)
            if not output and not error_text:
                chunks.append("（没有输出）")
            if completed.returncode != 0:
                chunks.append(f"（退出码 {completed.returncode}）")
        body = "\n\n".join(chunks)
        self._set_status(f"已获取 {package_name} 的信息", ok=True)
        self.push_screen(
            InfoScreen(f"{package_name} · 包信息", f"来自 {manager_name} 的原始输出", body)
        )

    def action_focus_search(self) -> None:
        try:
            tabs = self.query_one("#tabs", TabbedContent)
            tabs.active = "tab-search"
            self.query_one("#search-input", Input).focus()
        except Exception:
            pass

    def _upgrade_outdated_selected(self) -> None:
        row = self._selected_outdated()
        if row is None:
            self._set_status("请先选择一个可升级的包。", error=True)
            return
        manager_name = row.manager
        item = row.package
        try:
            cls = resolve_manager(manager_name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("upgrade"):
            self._set_status(f"{manager_name} 不支持升级", error=True)
            return
        opts = InstallOptions(global_=_installed_scope_global(manager_name), yes=True)
        try:
            commands = cls().upgrade([item.name], opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "确认升级",
                f"升级 {manager_name} 的 {item.name}（{item.current} → {item.latest}）？",
                commands,
            ),
            lambda ok: ok and self._run_commands(
                commands, f"升级 {item.name}", reload_installed=True, reload_outdated=True
            ),
        )

    def _upgrade_all_outdated(self) -> None:
        if not self._current_manager:
            return
        if self._current_manager == ALL_MANAGERS:
            managers = sorted({row.manager for row in self._outdated_current})
            targets = [name for name in managers if self._supports(name, "upgrade")]
            if not targets:
                self._set_status("当前列表里没有支持升级的包管理器。", error=True)
                return
            commands: list[Any] = []
            for manager_name in targets:
                try:
                    cls = resolve_manager(manager_name)
                    opts = InstallOptions(global_=_installed_scope_global(manager_name), yes=True)
                    commands.extend(cls().upgrade([], opts))
                except LunaError as exc:
                    self._set_status(str(exc), error=True)
                    return
            if not commands:
                self._set_status("没有可执行的升级命令。", error=True)
                return
            self.push_screen(
                ConfirmScreen(
                    "确认升级全部",
                    f"升级全部管理器的可升级包（{len(targets)} 个管理器）？",
                    commands,
                ),
                lambda ok: ok and self._run_commands(
                    commands, "升级全部管理器", reload_installed=True, reload_outdated=True
                ),
            )
            return
        try:
            cls = resolve_manager(self._current_manager)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("upgrade"):
            self._set_status(f"{self._current_manager} 不支持升级", error=True)
            return
        opts = InstallOptions(global_=_installed_scope_global(self._current_manager), yes=True)
        try:
            commands = cls().upgrade([], opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "确认升级全部",
                f"升级 {self._current_manager} 的全部可升级包？",
                commands,
            ),
            lambda ok: ok and self._run_commands(
                commands, f"升级 {self._current_manager} 全部", reload_installed=True, reload_outdated=True
            ),
        )

    def _install_from_search(self) -> None:
        selected = self._selected_search()
        if selected is None:
            self._set_status("请先选择一个搜索结果。", error=True)
            return
        manager_name, result = selected
        try:
            cls = resolve_manager(manager_name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("install"):
            self._set_status(f"{manager_name} 不支持安装", error=True)
            return
        self.push_screen(
            InstallModal(manager_name, cls, initial_package=result.name),
            lambda res: self._on_install_result(manager_name, res),
        )

    def _run_manager_action(self, label: str, builder, *, reload_installed: bool) -> None:
        if not self._current_manager:
            return
        try:
            cls = resolve_manager(self._current_manager)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        try:
            commands = builder(cls)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not commands:
            self._set_status(f"{self._current_manager} 没有可执行的命令。", error=True)
            return
        self.push_screen(
            ConfirmScreen(f"确认{label}", f"在 {self._current_manager} 执行{label}？", commands),
            lambda ok: ok and self._run_commands(
                commands, f"{self._current_manager} {label}", reload_installed=reload_installed, reload_outdated=True
            ),
        )

    def _set_default_current(self) -> None:
        if not self._current_manager or self._current_manager == ALL_MANAGERS:
            return
        try:
            config = load_config()
            config.default = self._current_manager
            config.enable(self._current_manager)
            save_config(config)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return
        self._default_name = self._current_manager
        self._refresh_sidebar()
        self._refresh_topbar()
        self._refresh_overview()
        self._set_status(f"已设为默认：{self._current_manager}", ok=True)
        self.notify(f"默认管理器已设为 {self._current_manager}", severity="information", timeout=4)

    def _overview_upgrade_all(self) -> None:
        if not self._current_manager:
            return
        try:
            cls = resolve_manager(self._current_manager)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("upgrade"):
            self._set_status(f"{self._current_manager} 不支持升级", error=True)
            return
        opts = InstallOptions(global_=_installed_scope_global(self._current_manager), yes=True)
        try:
            commands = cls().upgrade([], opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "确认升级全部",
                f"升级 {self._current_manager} 的全部包？",
                commands,
            ),
            lambda ok: ok and self._run_commands(
                commands, f"升级 {self._current_manager} 全部", reload_installed=True, reload_outdated=True
            ),
        )

    def _clear_history(self) -> None:
        count = len(self._history_entries)
        message = f"清空全部 {count} 条操作历史？" if count else "操作历史已经是空的。"
        self.push_screen(
            ConfirmScreen(
                "确认清空",
                message,
                [],
                danger=True,
                note="清空后无法恢复，历史文件会直接删除。",
            ),
            lambda ok: ok and self._do_clear_history(),
        )

    def _do_clear_history(self) -> None:
        from luna.history import clear_history

        try:
            count = clear_history()
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return
        self._history_entries = []
        self._history_visible = []
        self._history_loaded = True
        self._render_history_table()
        self._set_status(f"已清空 {count} 条历史记录", ok=True)
        self.notify(f"已清空 {count} 条历史记录", severity="information", timeout=4)

    # ---- 命令执行 ----

    def _run_commands(
        self,
        commands: list[Any],
        label: str,
        *,
        reload_installed: bool = True,
        reload_outdated: bool = False,
    ) -> None:
        self.run_worker(
            self._run_commands_async(commands, label, reload_installed=reload_installed, reload_outdated=reload_outdated),
            exclusive=True,
            group="action",
        )

    async def _run_commands_async(
        self,
        commands: list[Any],
        label: str,
        *,
        reload_installed: bool = True,
        reload_outdated: bool = False,
    ) -> None:
        if not commands:
            self._set_status("没有可执行的命令。", error=True)
            return
        self._set_status(f"正在执行：{label}…", loading=True)
        try:
            with self.app.suspend():
                execute(commands, dry_run=False, ask=False)
            if reload_installed:
                await self._load_installed(self._current_manager, announce=False)
            if reload_outdated:
                await self._check_outdated(self._current_manager)
            self._refresh_sidebar()
            self._refresh_overview()
            self._refresh_topbar()
            self._refresh_action_buttons()
            self._set_status(f"已完成：{label}", ok=True)
            self.notify(f"已完成：{label}", severity="information", timeout=3)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            self.notify(str(exc), severity="error", timeout=6)
        except Exception as exc:
            self._set_status(f"执行失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)


def run_tui(manager: str | None = None) -> None:
    """启动 luna TUI；manager 会先解析成规范的管理器名。"""
    if manager:
        manager = resolve_manager(manager).name
    LunaTUI(initial_manager=manager).run()
