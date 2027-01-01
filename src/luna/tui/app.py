"""luna 的交互式 TUI。"""

from __future__ import annotations

import asyncio
import shlex
import shutil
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

# 切换标签页后把焦点交给对应控件，保证快捷键可用
FOCUS_TARGETS: dict[str, str] = {
    "tab-installed": "#installed-table",
    "tab-outdated": "#outdated-table",
    "tab-search": "#search-input",
    "tab-overview": "#btn-overview-update",
    "tab-history": "#history-table",
}

CSS_PATH = "app.tcss"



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
        from rich.table import Table
        from rich.text import Text

        app = self._app_ref
        default = app._default_name or "未设置"
        available = sum(1 for path in app._available_map.values() if path)
        total = len(app._available_map) or 1
        left = Text.assemble(
            ("\uf0b3  ", "#cba6f7"),
            ("luna", "bold #cba6f7"),
            ("  包管理器控制台", "#9399b2"),
        )
        right = Text.assemble(
            ("默认 ", "#6c7086"),
            (default, "#a6e3a1"),
            ("   可用 ", "#6c7086"),
            (f"{available}/{total}", "#b4befe"),
            ("   ", "#6c7086"),
            (datetime.now().strftime("%H:%M"), "#6c7086"),
        )
        table = Table.grid(expand=True)
        table.add_column()
        table.add_column(justify="right")
        table.add_row(left, right)
        return table


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "cancel", "取消", show=False)]

    def __init__(self, title: str, message: str, commands: list[Any], *, danger: bool = False) -> None:
        super().__init__()
        self._title = title
        self._message = message
        self._commands = commands
        self._danger = danger

    def compose(self) -> ComposeResult:
        from rich.text import Text

        with Vertical(classes="modal-card"):
            yield Static(self._title, classes="modal-title")
            yield Static(self._message, classes="modal-sub")
            with VerticalScroll(classes="modal-command"):
                text = Text()
                if self._commands:
                    for command in self._commands:
                        text.append(command.render() + "\n", style="#b4befe")
                else:
                    text.append("（无命令）", style="#6c7086")
                yield Static(text, markup=False)
            with Horizontal(classes="modal-actions"):
                yield Button("取消", id="confirm-cancel", classes="btn-ghost")
                yield Button("确认", id="confirm-ok", classes="btn-danger" if self._danger else "btn-primary")

    def on_mount(self) -> None:
        try:
            self.query_one("#confirm-cancel", Button).focus()
        except Exception:
            pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm-ok":
            self.dismiss(True)
        else:
            self.dismiss(False)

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
            yield Static(f"安装包 · {self._manager_name}", classes="modal-title")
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
                yield Button("取消", id="install-cancel", classes="btn-ghost")
                yield Button("执行安装", id="install-confirm", classes="btn-primary")

    def on_mount(self) -> None:
        self._refresh_hint()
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
        from rich.text import Text

        packages = self._packages()
        global_, dev, trust = self._option_values()
        opts = InstallOptions(global_=global_, dev=dev, trust=trust, yes=True)
        hint = Text()
        if not packages:
            hint.append("请输入至少一个包名。", style="#6c7086")
        else:
            try:
                commands = self._cls().install(packages, opts)
            except LunaError as exc:
                hint.append(str(exc), style="#f38ba8")
                commands = []
            if commands:
                for command in commands:
                    hint.append(command.render() + "\n", style="#b4befe")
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
                yield Button("关闭", id="info-close", classes="btn-ghost")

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
        Binding("r", "refresh_current", "刷新", show=True),
        Binding("i", "install", "安装", show=True),
        Binding("v", "view_info", "信息", show=True),
        Binding("x", "uninstall_selected", "卸载", show=True),
        Binding("u", "upgrade_selected", "升级", show=True),
        Binding("o", "check_outdated", "检查更新", show=True),
        Binding("s", "focus_search", "搜索", show=True),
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
        self._installed: list[InstalledPackage] = []
        self._installed_visible: list[InstalledPackage] = []
        self._outdated_current: list[OutdatedPackage] = []
        self._search_rows: list[tuple[str, SearchResult]] = []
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
                yield Static("Enter 选择  i 安装  x 卸载", classes="side-hint")
            with Vertical(id="main"):
                with TabbedContent(initial="tab-installed", id="tabs"):
                    with TabPane("已安装", id="tab-installed"):
                        with Vertical(classes="pane"):
                            with Horizontal(classes="pane-header"):
                                yield Static("\uf03a  已安装的包", classes="pane-title")
                                yield Static("0", id="installed-count", classes="pill")
                            with Horizontal(classes="toolbar"):
                                yield Input(placeholder="过滤已安装的包…", id="installed-filter")
                                yield Button("刷新", id="btn-refresh-installed", classes="btn-ghost")
                            yield DataTable(id="installed-table", cursor_type="row", zebra_stripes=True)
                            with Horizontal(classes="actionbar"):
                                yield Button("安装包", id="btn-install", classes="btn-primary")
                                yield Button("卸载选中", id="btn-uninstall", classes="btn-danger")
                                yield Button("升级选中", id="btn-upgrade", classes="btn-ghost")
                                yield Button("查看信息", id="btn-info", classes="btn-ghost")
                                yield Static("选择一个包查看操作。", id="installed-detail", classes="detail-line")
                    with TabPane("可升级", id="tab-outdated"):
                        with Vertical(classes="pane"):
                            with Horizontal(classes="pane-header"):
                                yield Static("\uf0e7  可升级的包", classes="pane-title")
                                yield Static("0", id="outdated-count", classes="pill")
                            with Horizontal(classes="toolbar"):
                                yield Button("检查更新", id="btn-check-outdated", classes="btn-primary")
                                yield Button("升级选中", id="btn-outdated-upgrade", classes="btn-ghost")
                                yield Button("升级全部", id="btn-outdated-upgrade-all", classes="btn-ghost")
                            yield DataTable(id="outdated-table", cursor_type="row", zebra_stripes=True)
                            yield Static("按「检查更新」获取可升级包。", id="outdated-detail", classes="detail-line")
                    with TabPane("搜索", id="tab-search"):
                        with Vertical(classes="pane"):
                            with Horizontal(classes="pane-header"):
                                yield Static("\uf002  搜索包", classes="pane-title")
                                yield Static("0", id="search-count", classes="pill")
                            with Horizontal(classes="toolbar"):
                                yield Input(placeholder="输入关键词，按回车搜索…", id="search-input")
                                yield Button("搜索", id="btn-search", classes="btn-primary")
                                yield Button("范围：当前管理器", id="btn-search-scope", classes="btn-ghost")
                            yield DataTable(id="search-table", cursor_type="row", zebra_stripes=True)
                            with Horizontal(classes="actionbar"):
                                yield Button("安装选中", id="btn-search-install", classes="btn-primary")
                                yield Button("查看信息", id="btn-search-info", classes="btn-ghost")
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
                                yield Button("刷新", id="btn-refresh-history", classes="btn-ghost")
                                yield Button("清空历史", id="btn-clear-history", classes="btn-danger")
                            yield DataTable(id="history-table", cursor_type="row", zebra_stripes=True)
                            yield Static("仅记录实际执行过的底层命令。", id="history-detail", classes="detail-line")
        yield Static("", id="statusbar", classes="statusbar")
        yield Footer()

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
            self._refresh_overview()
            await self._load_installed(self._current_manager, announce=False)
            self._set_status("就绪", ok=True)
        except Exception as exc:
            self._set_status(f"初始化失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)

    # ---- 状态 / 刷新 ----

    def _pane_width(self) -> int:
        """表格可用宽度：屏幕宽度减去侧栏、内边距和边框。"""
        return max(48, self.size.width - 34 - 8)

    @staticmethod
    def _clip(text: str, width: int) -> str:
        """按列宽裁剪文本，超出部分用省略号代替。"""
        limit = max(1, width - 2)
        return text if len(text) <= limit else text[: limit - 1] + "…"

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

    def _set_status(self, text: str, *, loading: bool = False, ok: bool = False, error: bool = False) -> None:
        icon = "… " if loading else ("✓ " if ok else ("✗ " if error else "· "))
        style = "#f9e2af" if loading else ("#a6e3a1" if ok else ("#f38ba8" if error else "#6c7086"))
        try:
            self.query_one("#statusbar", Static).update(f"[{style}]{icon}{text}[/]")
        except Exception:
            pass

    def _refresh_topbar(self) -> None:
        try:
            self.query_one("#topbar", TopBar).refresh()
        except Exception:
            pass

    def _refresh_sidebar(self) -> None:
        try:
            option_list = self.query_one("#manager-list", OptionList)
        except Exception:
            return
        from rich.text import Text as RichText

        self._suppress_manager_events = True
        options: list[Option] = []
        available_names = [name for name in DETECTION_ORDER if self._available_map.get(name)]
        unavailable_names = [cls.name for cls in all_managers() if not self._available_map.get(cls.name)]
        for name in available_names + unavailable_names:
            available = bool(self._available_map.get(name))
            item = RichText()
            item.append("\uf0b3 " if available else "\uf05e ", style="#cba6f7" if available else "#6c7086")
            item.append(name, style="bold #cdd6f4" if available else "#6c7086")
            if available and name == self._default_name:
                item.append("  默认", style="#f9e2af")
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

    def _refresh_overview(self) -> None:
        if not self._current_manager:
            return
        try:
            cls = resolve_manager(self._current_manager)
        except LunaError:
            return
        available = bool(self._available_map.get(self._current_manager))
        version = self._versions.get(self._current_manager) if available else None
        config = load_config()
        default = self._default_name == self._current_manager
        from rich.table import Table
        from rich.text import Text

        header = Text()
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

        table = Table.grid(padding=(0, 1))
        table.add_column(width=18, style="#cba6f7")
        table.add_column(ratio=1)
        table.add_row("可执行文件", cls.executable)
        path = shutil.which(cls.executable) or "（未找到）"
        table.add_row("路径", path)
        table.add_row("分类", " / ".join(cls.categories) if cls.categories else "—")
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
        table.add_row("支持操作", capabilities or "—")
        features: list[str] = []
        if cls.requires_root:
            features.append("需要 root")
        if cls.supports_global:
            features.append("全局安装（-g）")
        if cls.supports_dev:
            features.append("开发依赖（-D）")
        if cls.supports_trust:
            features.append("信任脚本（--trust）")
        table.add_row("特性", " · ".join(features) if features else "无")
        if cls.supports("cache_clean"):
            try:
                clean = "、".join(command.render() for command in cls().cache_clean()) or "—"
            except LunaError:
                clean = "—"
            table.add_row("缓存清理", clean)
        else:
            table.add_row("缓存清理", "无内置清理命令")
        table.add_row("简介", cls.summary)
        try:
            self.query_one("#overview-body", Static).update(table)
        except Exception:
            pass
        # 按钮状态
        try:
            self.query_one("#btn-overview-update", Button).disabled = not cls.supports("update")
            self.query_one("#btn-overview-cache-clean", Button).disabled = not cls.supports("cache_clean")
            self.query_one("#btn-overview-upgrade-all", Button).disabled = not cls.supports("upgrade")
            self.query_one("#btn-overview-default", Button).disabled = default
        except Exception:
            pass

    # ---- 数据加载 ----

    async def _load_installed(self, name: str, *, announce: bool = True) -> None:
        self._installed_load_token += 1
        token = self._installed_load_token
        try:
            cls = resolve_manager(name)
        except LunaError as exc:
            if announce:
                self._set_status(str(exc), error=True)
            return
        if not cls.supports("list"):
            if token != self._installed_load_token or self._current_manager != name:
                return
            self._installed = []
            self._render_installed_table()
            if announce:
                self._set_status(f"{name} 不支持列出已安装的包", error=True)
            return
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
                return
            self._installed = []
            self._render_installed_table()
            self._set_status(f"读取失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return
        if token != self._installed_load_token or self._current_manager != name:
            return
        self._installed = sorted(packages, key=lambda item: item.name.lower())
        self._render_installed_table()
        if announce:
            self._set_status(f"{name}：{len(packages)} 个已安装包", ok=True)

    def _render_installed_table(self) -> None:
        try:
            table = self.query_one("#installed-table", DataTable)
        except Exception:
            return
        pane = self._pane_width()
        name_w, version_w = 32, 16
        extra_w = max(10, pane - name_w - version_w - 6)
        self._ensure_columns(
            table,
            [("包名", name_w), ("版本", version_w), ("备注", extra_w)],
        )
        query = ""
        try:
            query = self.query_one("#installed-filter", Input).value.strip().lower()
        except Exception:
            query = ""
        visible: list[InstalledPackage] = []
        for package in self._installed:
            haystack = f"{package.name} {package.version} {package.extra}".lower()
            if not query or query in haystack:
                visible.append(package)
        self._installed_visible = visible
        table.clear()
        for package in visible:
            table.add_row(
                self._clip(package.name, name_w),
                self._clip(package.version or "—", version_w),
                self._clip(package.extra or "—", extra_w),
            )
        try:
            count = self.query_one("#installed-count", Static)
            count.update(f"{len(visible)}/{len(self._installed)}")
        except Exception:
            pass
        if visible:
            try:
                table.move_cursor(row=0, animate=False)
            except Exception:
                pass
        self._update_installed_detail()

    def _update_installed_detail(self) -> None:
        try:
            detail = self.query_one("#installed-detail", Static)
        except Exception:
            return
        package = self._selected_installed()
        if package is None:
            if self._installed_visible:
                detail.update("选择一个包，按 x 卸载、u 升级。")
            else:
                detail.update("暂无已安装的包，按 i 安装。")
            return
        detail.update(f"{package.name}  {package.version or '—'}  {package.extra or ''}".strip())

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
        """用缓存填充可升级表格，返回是否有该管理器的缓存结果。"""
        cached = read_outdated_cache()
        if cached is None:
            return False
        _, managers = cached
        if name not in managers:
            return False
        rules = load_config().outdated_ignore
        self._outdated_current = [
            item for item in managers[name] if not is_ignored(name, item.name, rules)
        ]
        self._render_outdated_table()
        return True

    async def _check_outdated(self, name: str) -> None:
        """实时检查指定管理器的可升级包并写入缓存。"""
        if name != self._current_manager:
            return
        self._outdated_load_token += 1
        token = self._outdated_load_token
        try:
            cls = resolve_manager(name)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("outdated"):
            if token == self._outdated_load_token and self._current_manager == name:
                self._outdated_current = []
                self._render_outdated_table()
            self._set_status(f"{name} 不支持检查可升级的包", error=True)
            return

        # 先展示缓存（如果还没展示过），让界面立刻有内容
        if not self._show_cached_outdated(name):
            self._set_status(f"正在检查 {name} 的可升级包…", loading=True)
        else:
            self._set_status(f"正在检查 {name} 的可升级包（当前显示缓存）…", loading=True)
        self._refresh_sidebar()

        try:
            results, failures = await asyncio.to_thread(collect_outdated, [cls])
        except Exception as exc:  # noqa: BLE001 - 检查失败只提示，不影响界面
            if token == self._outdated_load_token and self._current_manager == name:
                self._set_status(f"检查失败：{exc}", error=True)
            self.notify(str(exc), severity="error", timeout=6)
            return
        if token != self._outdated_load_token or self._current_manager != name:
            return

        if name in results:
            rules = load_config().outdated_ignore
            self._outdated_current = [
                item for item in results[name] if not is_ignored(name, item.name, rules)
            ]
            self._outdated_counts[name] = len(self._outdated_current)
            self._render_outdated_table()
            try:
                await asyncio.to_thread(write_outdated_cache, results, merge=True)
            except Exception:  # noqa: BLE001 - 缓存写入失败不影响结果展示
                pass
            self._refresh_sidebar()

        if name in failures:
            self._set_status(f"{name} 检查失败：{failures[name]}", error=True)
            self.notify(failures[name], severity="warning", timeout=6)
            return
        self._set_status(f"{name}：{len(self._outdated_current)} 个可升级包", ok=True)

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
        table.clear()
        for item in self._outdated_current:
            table.add_row(
                self._clip(item.name, name_w),
                self._clip(item.current or "—", version_w),
                self._clip(item.latest or "—", version_w),
                self._clip(item.extra or "—", extra_w),
                self._clip(self._current_manager, manager_w),
            )
        try:
            self.query_one("#outdated-count", Static).update(str(len(self._outdated_current)))
        except Exception:
            pass
        try:
            detail = self.query_one("#outdated-detail", Static)
            if self._outdated_current:
                detail.update(f"共 {len(self._outdated_current)} 个可升级包，选择后按 u 升级。")
            else:
                detail.update("暂无可升级的包，按 o 检查更新。")
        except Exception:
            pass
        if self._outdated_current:
            try:
                table.move_cursor(row=0, animate=False)
            except Exception:
                pass

    def _selected_outdated(self) -> OutdatedPackage | None:
        try:
            table = self.query_one("#outdated-table", DataTable)
        except Exception:
            return None
        if table.row_count == 0:
            return None
        row = table.cursor_row
        if row < 0 or row >= len(self._outdated_current):
            return None
        return self._outdated_current[row]

    async def _do_search(self, query: str, scope: str) -> None:
        query = query.strip()
        if not query:
            self._set_status("请输入搜索关键词。", error=True)
            return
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
                    search_manager(cls.name, query, refresh=False, ttl=config.search_cache_ttl)
                ]
            else:
                outcomes = search_all(query, refresh=False, config=config)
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
            self._set_status("所有管理器都搜索失败了。", error=True)
            return
        rows: list[tuple[str, SearchResult]] = []
        for outcome in succeeded:
            for result in outcome.results:
                rows.append((outcome.manager, result))
        self._search_rows = rows
        self._render_search_table()
        self._set_status(f"搜索完成：{len(rows)} 条结果", ok=True)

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
                self._clip(result.name, name_w),
                self._clip(result.version or "—", version_w),
                self._clip(result.source or manager_name, source_w),
                self._clip(result.description or "—", description_w),
                self._clip(manager_name, manager_w),
            )
        try:
            self.query_one("#search-count", Static).update(str(len(self._search_rows)))
        except Exception:
            pass
        if self._search_rows:
            try:
                table.move_cursor(row=0, animate=False)
            except Exception:
                pass
        try:
            detail = self.query_one("#search-detail", Static)
            if self._search_rows:
                detail.update("选择结果后按「安装选中」，安装前会再次确认。")
            else:
                detail.update("暂无搜索结果。")
        except Exception:
            pass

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
        entries = entries[-500:]
        try:
            table = self.query_one("#history-table", DataTable)
        except Exception:
            return
        pane = self._pane_width()
        time_w = 21
        command_w = max(20, pane - time_w - 4)
        self._ensure_columns(table, [("时间", time_w), ("命令", command_w)])
        table.clear()
        for entry in reversed(entries):
            table.add_row(
                self._clip(entry.when, time_w),
                self._clip(shlex.join(entry.argv), command_w),
            )
        try:
            self.query_one("#history-count", Static).update(str(len(entries)))
        except Exception:
            pass
        self._history_loaded = True
        self._set_status(f"已加载 {len(entries)} 条历史记录", ok=True)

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
        self._render_installed_table()
        self._render_outdated_table()
        try:
            self.query_one("#installed-count", Static).update("…")
        except Exception:
            pass
        self._refresh_overview()
        self._refresh_topbar()
        self._refresh_sidebar()
        self._outdated_tab_loaded = False
        await self._load_installed(self._current_manager, announce=False)
        if self._active_tab == "tab-outdated":
            self.run_worker(self._open_outdated_tab(), exclusive=True, group="outdated")
        self._set_status(f"已切换到 {name}", ok=True)

    def on_resize(self) -> None:
        self._render_installed_table()
        self._render_outdated_table()
        self._render_search_table()

    @on(TabbedContent.TabActivated)
    def on_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        pane = event.pane
        if pane is None or pane.id is None:
            return
        # 切换动画期间可能收到过时的激活消息，只处理当前真正的标签页
        if pane.id != event.tabbed_content.active:
            return
        self._active_tab = pane.id
        self._focus_selector(FOCUS_TARGETS.get(pane.id, ""))

        if pane.id == "tab-outdated":
            self.run_worker(self._open_outdated_tab(), exclusive=True, group="outdated")
        elif pane.id == "tab-history" and not self._history_loaded:
            self.run_worker(self._load_history(), exclusive=True, group="history")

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
        if event.data_table.id == "installed-table":
            self._update_installed_detail()

    @on(DataTable.RowSelected)
    def on_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """在已安装 / 搜索结果上按回车查看包信息。"""
        if event.data_table.id in {"installed-table", "search-table"}:
            self.action_view_info()

    @on(Input.Changed)
    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "installed-filter":
            self._render_installed_table()

    @on(Input.Submitted)
    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search-input":
            self.run_worker(
                self._do_search(event.value, self._search_scope),
                exclusive=True,
                group="search",
            )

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
        if self._search_scope == "current":
            self._search_scope = "all"
            label = "范围：全部管理器"
        else:
            self._search_scope = "current"
            label = "范围：当前管理器"
        try:
            self.query_one("#btn-search-scope", Button).label = label
        except Exception:
            pass
        if self._last_search_query:
            self.run_worker(self._do_search(self._last_search_query, self._search_scope), exclusive=True, group="search")

    # ---- 操作 ----

    def action_refresh_current(self) -> None:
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
                self.run_worker(self._do_search(self._last_search_query, self._search_scope), exclusive=True, group="search")
        elif self._active_tab == "tab-history":
            self.run_worker(self._load_history(), exclusive=True, group="history")
        elif self._active_tab == "tab-overview":
            self._refresh_overview()

    def action_install(self) -> None:
        if not self._current_manager:
            self._set_status("请先选择一个管理器。", error=True)
            return
        try:
            cls = resolve_manager(self._current_manager)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("install"):
            self._set_status(f"{self._current_manager} 不支持安装", error=True)
            self.notify(f"{self._current_manager} 不支持安装", severity="warning", timeout=4)
            return
        self.push_screen(
            InstallModal(self._current_manager, cls),
            lambda result: self._on_install_result(self._current_manager, result),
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
            reload_installed=manager_name == self._current_manager,
            reload_outdated=False,
        )

    def action_uninstall_selected(self) -> None:
        package = self._selected_installed()
        if package is None:
            self._set_status("请先选择一个已安装的包。", error=True)
            return
        if not self._current_manager:
            return
        try:
            cls = resolve_manager(self._current_manager)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("uninstall"):
            self._set_status(f"{self._current_manager} 不支持卸载", error=True)
            self.notify(f"{self._current_manager} 不支持卸载", severity="warning", timeout=4)
            return
        opts = InstallOptions(global_=_installed_scope_global(self._current_manager), yes=True)
        try:
            commands = cls().uninstall([package.name], opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "确认卸载",
                f"从 {self._current_manager} 卸载 {package.name} ？",
                commands,
                danger=True,
            ),
            lambda ok: ok and self._run_commands(
                commands, f"卸载 {package.name}", reload_installed=True, reload_outdated=True
            ),
        )

    def action_upgrade_selected(self) -> None:
        package = self._selected_installed()
        if package is None:
            self._set_status("请先选择一个已安装的包。", error=True)
            return
        if not self._current_manager:
            return
        try:
            cls = resolve_manager(self._current_manager)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        if not cls.supports("upgrade"):
            self._set_status(f"{self._current_manager} 不支持升级", error=True)
            self.notify(f"{self._current_manager} 不支持升级", severity="warning", timeout=4)
            return
        opts = InstallOptions(global_=_installed_scope_global(self._current_manager), yes=True)
        try:
            commands = cls().upgrade([package.name], opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "确认升级",
                f"升级 {self._current_manager} 的 {package.name} ？",
                commands,
            ),
            lambda ok: ok and self._run_commands(
                commands, f"升级 {package.name}", reload_installed=True, reload_outdated=True
            ),
        )

    def action_check_outdated(self) -> None:
        if not self._current_manager:
            return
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
        package = self._selected_installed()
        if package is None:
            self._set_status("请先选择一个已安装的包。", error=True)
            return
        self._open_info(self._current_manager, package.name)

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
        item = self._selected_outdated()
        if item is None:
            self._set_status("请先选择一个可升级的包。", error=True)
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
            commands = cls().upgrade([item.name], opts)
        except LunaError as exc:
            self._set_status(str(exc), error=True)
            return
        self.push_screen(
            ConfirmScreen(
                "确认升级",
                f"升级 {self._current_manager} 的 {item.name}（{item.current} → {item.latest}）？",
                commands,
            ),
            lambda ok: ok and self._run_commands(
                commands, f"升级 {item.name}", reload_installed=True, reload_outdated=True
            ),
        )

    def _upgrade_all_outdated(self) -> None:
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
        if not self._current_manager:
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
        self.push_screen(
            ConfirmScreen("确认清空", "清空全部操作历史？", [], danger=True),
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
        self._history_loaded = False
        self.run_worker(self._load_history(), exclusive=True, group="history")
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
            self._set_status(f"已完成：{label}", ok=True)
            self.notify(f"已完成：{label}", severity="information", timeout=3)
            if reload_installed:
                await self._load_installed(self._current_manager, announce=False)
            if reload_outdated:
                await self._check_outdated(self._current_manager)
            self._refresh_sidebar()
            self._refresh_overview()
            self._refresh_topbar()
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
