# AGENTS.md

luna 是一个统一管理多个包管理器的 Python CLI（Typer + Rich），界面与文档均为中文。源码在 `src/luna/`，详细用法见 `README.md`（改动 CLI 行为时同步更新它）。

## 开发命令

```bash
uv sync
uv run luna --help          # 或 uv run python -m luna --help
uv build                    # 构建 wheel / sdist（需要 Python 3.14）
```

- 要求 Python >= 3.14（`.python-version` 为 `3.14`），`pyproject.toml` 默认使用清华 PyPI 镜像，CI 中用 `UV_DEFAULT_INDEX` 覆盖为官方源。
- 仓库目前**没有测试套件，也没有 lint/format 配置**（`.ruff_cache` 只是残留）。验证改动用 `uv run luna ...`，会修改系统的命令务必加 `--dry-run`；可用 `LUNA_CONFIG_DIR` / `LUNA_CACHE_DIR` / `LUNA_STATE_DIR` 指向临时目录避免污染用户配置。

## 架构要点

- 入口：`luna = luna:main` → `src/luna/__init__.py:main`。先走 `fastpath.py`（无参数欢迎页、`--version`、`config get/path`、cache 清理、daemon、`skills path` 等高频命令，不加载 Typer/Rich），未命中再进 `cli.py`。新增高频命令时注意是否需要放进 fastpath；普通命令在 `cli.py` 的 `_COMMAND_MODULES` / `_GROUP_MODULES` 中按需懒加载，新命令模块必须登记在那里才会生效。
- 包管理器适配器：`src/luna/managers/*.py` 用 `@register` 装饰 `PackageManager` 子类；注册是懒加载的，新增管理器必须同时更新 `src/luna/catalog.py` 的四个常量（`MANAGER_MODULES`、`MANAGER_NAME_TO_MODULE`、`DETECTION_ORDER`、`MANAGER_EXECUTABLES`）。`aur.py` 同时注册 `paru` 和 `yay`。
- 适配器约定：能力由 `capabilities` frozenset 声明，基类 `require()` 统一报错；`install`/`uninstall`/`upgrade`/`info` 等方法**只返回 `list[Command]`**，不要自己执行，dry-run / 确认 / 提权（sudo/doas）/ 历史记录由 `runner.py` 与命令层统一处理；只读查询用 `capture()`（带 `LC_ALL=C` 与超时配置）。
- 命令层：`src/luna/commands/` 每个模块提供 `register(app)`；复用 `commands/_helpers.py` 的 `add_command`（注册隐藏别名）、`resolve_package_groups`（`管理器:包` 前缀 + `-m`）、`auto_confirm`、`warn_ignored_install_flags`。所有修改操作都要支持 `--dry-run` 和 `-y`/`auto_confirm` 确认。
- `cli.py:_localize_typer()` 会在导入时把 Typer 内置的英文提示（用法、面板标题、`--help` 说明、常见参数错误）换成中文，并通过 `display_type_rich` 隐藏 `<str>` / `<bool>` 类型列；新增命令无需额外处理。
- 输出统一用 `src/luna/theme.py` 的 `console` / `success` / `info` / `warn` / `error` 及 Catppuccin 紫色系样式名，不要硬编码颜色；帮助文本主题在 `cli.py:_configure_help_theme`。
- TUI：`src/luna/tui/app.py` 是 Textual App（CSS、BINDINGS、`InstallModal` / `ConfirmScreen` / `InfoScreen` 三个模态框），命令行入口 `commands/tui.py` + `fastpath.py` 的 `_handle_tui`（跳过 Typer 直接进 Textual）；多管理器搜索的共用逻辑在 `search.py`，CLI 与 TUI 都调用它。TUI 里所有会修改系统的操作都要先经过 `ConfirmScreen`，执行时用 `app.suspend()` 让出终端。
- 数据位置：`paths.py` 管理配置/缓存/状态目录（均支持 `LUNA_*_DIR` 环境变量）；缓存逻辑在 `cache.py`，操作历史在 `history.py`，skills 管理在 `src/luna/skills/` + `commands/skills.py`。

## 发布与提交

- 版本号同时写在 `pyproject.toml` 和 `src/luna/__init__.py` 的 `__version__`，必须一起改；发布提交风格如 `chore(release): v0.1.5`。
- 推送 `v*` 标签触发 `.github/workflows/release.yml`：`uv build` 后创建/更新 GitHub Release 附件。不要手动提交 `dist/`。
- 提交使用 Conventional Commits，描述用中文（如 `feat(cache): ...`、`fix(ci): ...`）。
