# luna

![Built with OpenCode](assets/opencode-built-with-mocha.svg)

统一多个包管理器的命令行工具：用一个命令管理 pacman / apt / brew / npm / bun / uv / mise 等包管理器。使用 `uv` 管理项目，基于 `typer` 和 `rich` 构建，终端输出采用 Catppuccin 紫色系配色。

## 目录

- [特性](#特性)
- [安装](#安装)
- [快速开始](#快速开始)
- [命令一览](#命令一览)
- [交互式控制台（TUI）](#交互式控制台tui)
- [快照与迁移](#快照与迁移)
- [mise 工具管理](#mise-工具管理)
- [当前目录项目管理（uv）](#当前目录项目管理uv)
- [Skills 管理](#skills-管理)
- [支持的管理器](#支持的管理器)
- [配置](#配置)
- [缓存](#缓存)
- [性能与后台守护进程](#性能与后台守护进程)
- [欢迎页与艺术字](#欢迎页与艺术字)
- [Shell 补全](#shell-补全)
- [开发](#开发)
- [发布](#发布)

## 特性

- 用一个命令完成 `install` / `uninstall` / `search` / `update` / `upgrade` / `list` / `info` / `outdated` / `which` / `stats` 等操作
- 用 `luna snapshot` 在当前目录生成 TOML 包快照，迁移到另一台机器后用 `luna restore` 按快照恢复安装
- 独立的 `luna mise` 命令组：查看 mise 状态与工具版本、搜索 / 安装 / 使用 / 卸载工具、检查与升级更新，以及运行 mise 任务
- 更新检查支持 pacman / AUR 助手 / apt / brew / npm / bun / uv / mise，并可通过配置调整检查超时
- 搜索支持 `--all` 并发搜索所有可用且支持搜索的包管理器，统一表格展示管理器列并复用各自的搜索缓存
- 用 `管理器:包` 前缀临时指定包管理器，例如 `luna i bun:@scope/pkg@1.0.0 -g --trust`
- 支持 `uv`（uv tool）和 `mise`（版本/工具管理），`mise` 的带冒号标识符可原样透传
- 独立的 `luna project` 命令组管理当前目录的 uv 项目：状态查看、init、add / remove 依赖、sync、lock、run、tree、version 和升级依赖，支持 `--dry-run` 与确认
- 用 `luna use <管理器>` 把包管理器纳入 luna，并设为默认管理器
- 独立的 `luna skills` 命令组同时管理全局 skills（默认 `~/.agents/skills/`）和项目级 skills（`.agents/skills/`，`-p/--project`）：安装、更新、移除、搜索、查看详情、初始化模板，以及链接到 Claude Code / OpenCode / Codex 等 agent 目录
- 没有配置时自动探测系统中可用的包管理器（系统包管理器优先）
- 搜索、列表、更新检查和管理器详情等只读命令直接解析底层输出，展示为统一表格
- 搜索结果本地缓存（可配置有效期和显示上限），支持强制刷新；`luna cache` 按分类展示搜索 / 探测 / 版本 / 更新检查缓存占用，支持 `--json`
- `luna outdated` 支持按包名或 `管理器:包名` 忽略指定包（`--ignore` 临时忽略，`settings.outdated_ignore` 持久忽略，支持 `*` 通配符）
- 推送 `v*` 标签时自动通过 GitHub Actions 和 `uv build` 构建 wheel 与源码包并发布到 GitHub Release
- 统一管理所有包管理器及 luna 自身的缓存：`luna cache list` 过滤和查看过期状态，`luna cache clear` 按分类清理，`luna cache prune` 清理过期 / 损坏 / 临时缓存，`luna cache purge` 调用各包管理器的缓存清理命令
- 记录实际执行过的底层命令历史，支持关键词过滤和 JSON 输出
- 所有会修改系统的命令都支持 `--dry-run` 预览将要执行的命令
- 在交互式终端中执行修改操作前会先确认，直接回车即执行（`-y` 或配置 `auto_confirm` 可跳过；非交互环境自动跳过）
- 需要 root 的系统包管理器自动使用 `sudo` / `doas`（已经是 root 时不加）；只读的 `info` 不会提权
- 帮助信息、参数错误提示和补全选项说明都是中文；带 `管理器:` 前缀但拼错时会提示可能想用的管理器
- 支持 shell 补全（`luna --install-completion`），可补全管理器名、配置项与取值、缓存类型、skills 名称与 agent、项目依赖 / 依赖组 / extras、可升级包和版本升级方式等
- `luna tui` 打开基于 Textual 的交互式控制台：左侧列出所有包管理器，右侧用标签页查看已安装包、可升级包、搜索结果、管理器概览和操作历史，常用操作（安装 / 卸载 / 升级 / 查看信息）都在界面里完成
- 只输入 `luna` 时展示左对齐的紧凑欢迎页，合并状态行并只保留常用命令，包含最近操作、全局 / 项目 skills 数量和当前 uv 项目摘要；艺术字由 figlet 生成并保存在 `src/luna/assets/banner.txt`
- 管理器版本、可用性和更新检查结果会缓存，`luna managers` 并行探测版本；无参数、`--version`、`config get/path` 等高频路径不加载 Typer / Rich
- 可选的后台守护进程 `luna daemon` 定期刷新缓存
- 支持 shell 补全（`luna --install-completion` / `luna --show-completion`）
- 错误提示更友好：未知管理器或配置项会给出相近名称建议，空状态会附带下一步操作提示

## 安装

```bash
uv sync
uv run luna --help
```

或者安装成全局工具：

```bash
uv tool install .
luna --help
```

也可以直接从 GitHub 安装：

```bash
uv tool install git+https://github.com/FLT18355/luna
```

## 快速开始

```bash
# 把 pacman 纳入 luna 并设为默认
luna use pacman

# 直接运行 luna 查看欢迎页（艺术字、默认管理器、常用命令）
luna

# 使用默认管理器安装（等价于 sudo pacman -S --needed ripgrep）
luna i ripgrep

# 用 bun: 前缀指定管理器，-g 全局安装，--trust 信任生命周期脚本
luna i bun:@scope/pkg@1.0.0 -g --trust

# 用 uv 安装 Python 命令行工具（uv tool install）
luna i uv:ruff -g

# 用 mise 全局安装工具，-g 会写入 mise 的全局配置
luna i 'mise:github:BurntSushi/ripgrep@latest' -g

# mise 标识符可以带冒号和括号，整段用引号包住即可原样传给 mise
luna i 'mise:git(xxx):xxx' -g

# 用 luna mise 直接操作 mise：状态、工具版本和任务
luna mise
luna mise ls --installed node
luna mise search node
luna mise use -g node@24
luna mise install
luna mise upgrade
luna mise run build

# 用 -m 强制指定管理器
luna i -m npm typescript -g

# 刷新包索引（pacman 下等价于 sudo pacman -Sy）
luna update

# 升级已安装的包（pacman 下等价于 sudo pacman -Syu）
luna upgrade

# 搜索包（默认管理器）
luna search ripgrep

# 搜索所有可用管理器
luna search --all ripgrep

# 检查可升级的包
luna outdated

# 查找某个命令或包由哪个管理器安装
luna which rg

# 查看各管理器的已安装包数量和缓存中的可升级数量
luna stats

# 生成当前目录的包快照（luna-snapshot.toml），方便迁移
luna snapshot
# 在另一台机器上按快照恢复安装
luna restore luna-snapshot.toml

# 查看操作历史
luna history

# 打开交互式控制台（Textual TUI）
luna tui

# 管理全局 skills：搜索、安装、查看、更新和移除
luna skills search git
luna skills add owner/repo --skill my-skill
luna skills list
luna skills info my-skill
luna skills update --check
luna skills rm my-skill

# 在当前 uv 项目中工作（封装 uv init / add / remove / sync / lock / run / tree / version）
luna project
luna project add requests
luna project add pytest ruff -D
luna project sync
luna project run python -V
luna project tree -d 1

# 项目级 skills：安装到当前目录的 .agents/skills/，锁定在 skills-lock.json
luna skills add owner/repo -p
luna skills list -p
luna skills sync -p
luna skills update -p --check
```

## 命令一览

| 命令 | 别名 | 说明 |
| --- | --- | --- |
| `luna install <包...>` | `i`, `add` | 安装包，支持 `管理器:包` 前缀和选项透传 |
| `luna uninstall <包...>` | `remove`, `rm` | 卸载包（支持 `-g` 全局卸载） |
| `luna search <关键词>` | `s`, `find` | 搜索包，结果会缓存；`--all` 搜索所有可用且支持搜索的管理器 |
| `luna update` | `refresh` | 刷新包管理器的索引 / 元数据 |
| `luna upgrade [包...]` | `up` | 升级全部或指定包 |
| `luna list` | `ls` | 列出已安装的包 |
| `luna info <包...>` | `show` | 查看包信息（直接展示底层管理器的原始输出） |
| `luna which <包或命令>` | `where` | 在可用管理器中查找已安装的包和命令路径；支持 `-m/--manager`、`--exact`、`--json` |
| `luna stats` | `stat` | 统计各管理器的已安装包数量、去重包名数和缓存中的可升级数量；支持 `-m/--manager`、`--json` |
| `luna snapshot [输出]` | `snap` | 在当前目录生成 `luna-snapshot.toml`（或指定路径），统计 `luna use` 纳入的管理器的已安装包；支持 `-m/--manager`、`-o/--output`（`-` 输出到标准输出） |
| `luna restore [快照]` | `apply` | 从快照文件按管理器安装包，默认跳过已安装的包；支持 `--force`、`--trust`、`--dry-run`、`-y` |
| `luna outdated` | `old` | 检查可升级的包，`--all` 检查所有可用的支持更新的管理器，`--cached` 使用缓存结果，`-i/--ignore` 本次忽略指定包 |
| `luna history` | `hist` | 查看实际执行过的底层命令；支持 `--limit`、`--search`、`--json`、`--clear` |
| `luna tui` | `ui` | 打开交互式控制台（Textual），支持 `-m/--manager` 指定初始管理器 |
| `luna version` | — | 显示 luna 版本（等价于 `luna --version`） |
| `luna daemon` | — | 查看后台守护进程状态；子命令 `start` / `stop` / `status` / `refresh` / `log` |
| `luna cache` | — | 显示缓存概况与分类占用（搜索 / 探测 / 版本 / 更新检查），支持 `--json` |
| `luna cache list` | `ls` | 列出搜索缓存条目；支持 `-m/--manager`、`--expired`、`--json` |
| `luna cache clear [分类...]` | `clean`, `rm` | 清空 luna 缓存或指定分类（`search` / `probe` / `versions` / `outdated` / `all`）；支持 `--dry-run`、`--json` |
| `luna cache prune` | — | 清理过期的搜索 / 探测 / 版本缓存以及损坏、临时文件；支持 `--dry-run`、`--json` |
| `luna cache purge [管理器...]` | — | 调用各包管理器自己的缓存清理命令；不指定管理器时清理全部可用的 |
| `luna cache path [分类]` | — | 输出缓存根目录或指定分类的路径（`search` / `probe` / `versions` / `outdated`） |
| `luna use [管理器]` | — | 纳入并设为默认；不带参数时显示当前配置 |
| `luna managers [管理器]` | `m` | 列出所有支持的包管理器；指定名称时查看单个管理器详情；`--refresh` 忽略版本缓存重新探测 |
| `luna config` | — | 显示当前配置 |
| `luna config get <键>` | — | 读取配置项（纯文本输出） |
| `luna config set <键> <值>` | — | 修改配置项 |
| `luna config add <键> <值...>` | — | 向列表型配置项（目前为 `outdated_ignore`）添加值 |
| `luna config remove <键> <值...>` | — | 从列表型配置项（目前为 `outdated_ignore`）移除值 |
| `luna config path` | — | 输出配置文件路径 |
| `luna doctor` | — | 检查运行环境、配置、包管理器、全局 skills 以及当前项目 skills（如存在）状态 |
| `luna project` | — | 不带子命令时显示当前 uv 项目状态（等价于 `luna project status`） |
| `luna project status` | `info` | 查看 uv 项目名称、依赖、依赖组、锁文件、虚拟环境和 uv 版本，支持 `--json` |
| `luna project init [目录]` | — | 初始化 uv 项目（封装 `uv init`，支持 `--lib` / `--app` / `--package` / `--bare` / `-p` 等） |
| `luna project add <包...>` | `a` | 添加依赖（`-D/--dev`、`--group`、`--optional`、`-r/--requirements`、`--no-sync`、`-U`） |
| `luna project remove <包...>` | `rm`, `uninstall` | 移除依赖（支持 `-D/--dev`、`--group`、`--optional`、`--no-sync`） |
| `luna project sync` | — | 同步虚拟环境和锁文件（支持 `--extra`、`--all-extras`、`--no-dev`、`--only-dev`、`--group`、`--all-groups`、`--upgrade`、`--locked`、`--frozen` 等） |
| `luna project lock` | — | 更新 `uv.lock`（`-U/--upgrade`、`-P/--upgrade-package`、`--check`） |
| `luna project run <命令...>` | — | 在项目虚拟环境中运行命令（封装 `uv run`，命令参数原样透传） |
| `luna project tree` | — | 显示依赖树（`-d/--depth`、`--no-dev`、`--all-groups`、`--outdated`、`--invert` 等） |
| `luna project version [版本]` | — | 读取或更新项目版本号（`--bump`、`--short`、`--no-sync`） |
| `luna project upgrade [包...]` | `up` | 升级依赖并同步环境（封装 `uv sync --upgrade --upgrade-package ...`） |
| `luna mise` | — | 不带子命令时显示当前目录的 mise 状态摘要（等价于 `luna mise status`），支持 `--json` |
| `luna mise status` | — | 显示 mise 版本、配置文件、当前工具、任务和环境变量摘要；支持 `--json` |
| `luna mise list [工具...]` | `ls` | 列出 mise 工具、版本、状态和配置来源；支持 `-c/--current`、`-g/--global`、`-i/--installed`、`--json` |
| `luna mise search <关键词>` | `s`, `find` | 搜索 mise 可安装的工具；支持 `-n/--limit`、`--json` |
| `luna mise install [工具...]` | `i` | 安装当前配置里的工具或指定工具版本；支持 `-f/--force`、`--locked`、`--dry-run`、`-y` |
| `luna mise use <工具...>` | `add` | 安装工具并写入 mise 配置；支持 `-g/--global`、`-f/--force`、`-e/--env`、`-p/--path`、`--pin`、`--dry-run`、`-y` |
| `luna mise unuse <工具...>` | — | 从 mise 配置移除工具并清理不用的安装；支持 `-g/--global`、`-e/--env`、`-p/--path`、`--no-prune`、`--dry-run`、`-y` |
| `luna mise uninstall [工具...]` | `rm`, `remove` | 移除已安装版本但保留配置请求；支持 `-a/--all`、`--project`、`--dry-run`、`-y` |
| `luna mise upgrade [工具...]` | `up` | 升级 mise 工具；支持 `-g/--global`、`-b/--bump`、`--pin`、`--dry-run`、`-y` |
| `luna mise outdated [工具...]` | `out` | 检查可升级的 mise 工具；支持 `-b/--bump`、`--inactive`、`-g/--global`、`--json` |
| `luna mise run <任务...>` | `r` | 运行当前项目的 mise 任务，任务参数和 mise 任务选项原样透传 |
| `luna skills` | — | 不带子命令时等价于 `luna skills list`，列出 skills（默认全局，`-p` 当前项目） |
| `luna skills list` | `ls` | 列出指定作用域已安装的 skills，支持 `--json`、`-p/--project`、`-g/--global` |
| `luna skills install <来源>` | `i`, `add` | 从 GitHub / Git / 本地目录安装 skills 并链接到 agent 目录；支持 `-p/--project` |
| `luna skills remove <名称...>` | `rm`, `uninstall` | 移除指定作用域的 skills、相关软链接和锁文件记录；支持 `--all`、`-p` |
| `luna skills update [名称...]` | `up`, `upgrade` | 从锁文件记录的来源更新 skills；支持 `--check`、`--dry-run`、`-p` |
| `luna skills search <关键词>` | `s`, `find` | 在 skills.sh 搜索 skills；`--local` 只搜索本地已安装项，可配合 `-p` 搜索项目 |
| `luna skills info <名称>` | `show` | 查看已安装 skill 的路径、作用域、来源、commit、链接的 agent 和文件列表；支持 `-p` |
| `luna skills init <名称>` | — | 创建新的 `SKILL.md` 模板（`-p/--project` 创建到当前项目） |
| `luna skills link <名称...>` | — | 把已安装的 skill 链接到各 agent 的 skills 目录；支持 `-p` |
| `luna skills unlink <名称...>` | — | 移除 agent 目录中指向共享 skills 的软链接（保留共享目录）；支持 `-p` |
| `luna skills sync` | — | 为全部已安装 skills 补齐 agent 链接并清理失效的共享链接；支持 `-p` |
| `luna skills path` | — | 输出 skills 目录路径（快速路径，纯文本；`-p` 输出项目目录） |

### install 的选项

| 选项 | 说明 |
| --- | --- |
| `-m, --manager <名称>` | 强制使用指定的包管理器 |
| `-g, --global` | 全局安装（uv / mise / bun / npm / pnpm / yarn） |
| `-D, --dev` | 作为开发依赖安装（bun / npm / pnpm / yarn） |
| `--trust` | 信任安装脚本（bun 专用） |
| `-y, --yes` | 自动确认，不进行交互询问 |
| `--dry-run` | 只显示将要执行的命令，不实际运行 |

`--global` 和 `--dev` 不能同时使用。不在 luna 选项列表里的未知选项会原样透传给底层包管理器；带值的透传选项请使用 `--opt=value` 形式（例如 `luna i -m bun foo --cwd=/tmp`）。如果当前管理器不支持某个选项（例如给 pacman 传 `-g`），会给出提示并忽略。

在交互式终端中，`install`、`uninstall`、`upgrade`、`update` 和 `cache purge` 会先列出将要执行的命令并询问是否继续；直接回车（或输入 `y`）即执行，输入 `n` 取消。使用 `-y` / `--yes` 或开启配置 `auto_confirm` 可跳过确认；`--dry-run` 和非交互环境（管道、脚本）不会询问。

说明：

- `uv` 使用 `uv tool` 管理命令行工具，`uv tool install` 本身就是全局安装，因此 `-g` 不会改变命令。
- `mise` 安装使用 `mise use`，带 `-g` 时写入全局配置（默认 `~/.config/mise/config.toml`），不带 `-g` 时写入当前项目配置；卸载使用 `mise unuse`，会移除配置请求并清理不再使用的安装。
- `mise` 的标识符（如 `github:BurntSushi/ripgrep@latest`、`git(xxx):xxx`）可能包含多个冒号或括号。luna 只把第一个冒号前的内容当作管理器前缀，剩余部分原样传给 mise；在 shell 中输入带括号的参数时请用引号包住整段。

### upgrade 的行为

- 不带包名时升级全部（例如 pacman：`sudo pacman -Syu`，加 `-y` 会追加 `--noconfirm`）
- 带包名时只升级指定包，同样支持 `管理器:` 前缀
- `uv` 不带包名时为 `uv tool upgrade --all`；`mise` 不带包名时为 `mise upgrade`

### outdated 的行为

`luna outdated` 检查默认管理器；`-m <管理器>` 指定管理器；`--all` 检查所有当前可用且支持检查更新的管理器，并在表格中显示管理器列。

支持检查更新的管理器：`pacman`、`paru`、`yay`、`apt`、`brew`、`npm`、`bun`、`uv`、`mise`。

- 系统包管理器的结果取决于本地索引是否已刷新，可先执行 `luna update`
- `uv` 读取 `uv tool list --outdated --show-version-specifiers`
- `mise` 读取 `mise outdated --json`
- `npm` 读取全局包的 `npm outdated -g --json`
- `bun` 读取全局包的 `bun outdated -g`
- 每次实时检查后会把结果写入 `~/.cache/luna/outdated.json`，`luna outdated --cached`（可配合 `-m` / `--all`）可以立即查看最近一次的结果，不重新运行底层命令
- 默认单个管理器的检查超时为 15 秒，可用 `luna config set outdated_timeout <秒>` 调整，`0` 表示不限制
- 表格下方会给出升级示例，例如 `luna upgrade -m uv ruff`
- 忽略指定包：`luna outdated -m uv --ignore luna` 只在本次检查忽略（`-i` 可重复，也可写 `uv:luna`）；需要持久忽略时使用 `luna config add outdated_ignore uv:luna`（或 `luna config set outdated_ignore "uv:luna,npm:typescript"`）。规则写 `包名` 忽略所有管理器的同名包，写 `管理器:包名` 只忽略指定管理器；两边都支持 `*`、`?` 通配符（如 `npm:@scope/*`、`uv:*`）。被忽略的包仍会写入缓存，取消忽略后 `--cached` 就能重新看到；表格下方会提示本次忽略的数量和名称
- 在 `luna outdated` 中临时取消配置里的忽略规则可用 `luna config remove outdated_ignore <规则>`；`luna config` 会显示当前的忽略列表

### history 的行为

实际执行成功且真正调用底层管理器的命令会记录到状态目录的 `history.jsonl`（默认 `~/.local/state/luna/history.jsonl`）。`--dry-run`、`search` / `list` / `outdated` / `info` 等只读操作不会写入历史。可以通过 `luna config set history_enabled false` 关闭记录。

- `luna history -n 5` 查看最近 5 条；`-n 0` 查看全部
- `luna history -s pacman` 按关键词过滤命令
- `luna history --json` 每行输出一条 JSON，方便脚本处理
- `luna history --clear` 清空历史；记录关闭时也会给出提示

## 交互式控制台（TUI）

`luna tui`（别名 `luna ui`）打开一个基于 [Textual](https://textual.textualize.io/) 的全屏界面，配色沿用 Catppuccin Mocha 紫色系。左侧固定列出 `ALL`（汇总查看全部管理器）和所有内置管理器，带默认可视化标记和可升级包数量，右侧分标签页展示内容。

| 标签页 | 内容 |
| --- | --- |
| 已安装 | 当前管理器或 `ALL` 下已安装的包，支持按包名 / 管理器 / 版本 / 备注实时过滤 |
| 可升级 | 当前管理器或 `ALL` 下的可升级包，支持过滤，可单个或全部升级 |
| 搜索 | 在当前管理器或全部管理器中搜索，可直接安装搜索结果；`ALL` 模式下固定搜索全部管理器 |
| 概览 | 单个管理器的路径、版本、状态、支持的操作和缓存清理命令；`ALL` 下展示全部管理器对比表，以及设为默认 / 刷新索引 / 清理缓存 / 升级全部 |
| 历史 | `luna history` 记录过的底层命令，支持关键词过滤和查看完整命令 |

在 `ALL` 视图里，列表会多出「管理器」列用来区分包的归属：卸载、升级和查看信息会自动使用该包所属的管理器；安装则使用默认管理器（未设置可用默认管理器时会提示先选具体管理器）；概览页的动作按钮会禁用，需要切到单个管理器执行。列表为空或没有匹配结果时会显示居中提示；加载和检查过程中，底部状态栏会显示动态进度。操作按钮会根据当前管理器的能力和选中项自动启用或禁用。

常用操作：

- `0` 切换到 `ALL` 汇总查看全部管理器；`Enter` 在左侧切换管理器，右侧数据随之刷新；`[` / `]` 在 `ALL` 和可用管理器间快速切换，`m` 直接把焦点移到管理器列表
- `i` 安装（弹出输入框，实时预览将要执行的命令，可勾选全局 / 开发依赖 / 信任脚本）；在搜索页按下会安装选中的搜索结果
- `v` 或 `Enter` 查看选中包的原始信息（在历史页查看完整命令），`x` 卸载，`u` 升级（在「可升级」页升级当前行）
- `o` 跳到「可升级」页并检查更新，`r` 刷新当前标签页，`Shift+R` 强制刷新（搜索会跳过缓存）
- `s` 跳到搜索并聚焦输入框，`/` 聚焦当前页的过滤框，`Esc` 清空输入或返回列表
- `?` 或 `F1` 打开快捷键帮助，`1`~`5` 切换标签页，`0` 切换到 `ALL`，`q` 或 `Ctrl+Q` 退出

所有会修改系统的操作都会先弹出确认框，里面显示将要执行的完整命令（需要 root 时自动带 `sudo` / `doas`）；确认框里按 `Enter` / `y` 确认或按 `Esc` / `n` 取消（危险操作默认聚焦取消）。确认后界面会暂时让出终端执行命令，命令结束后自动刷新列表。搜索与可升级结果复用 `luna` 的缓存，不必重复等待。

如果运行环境不是交互式终端（例如管道或 CI），`luna tui` 会直接报错退出，不会启动界面。

## 快照与迁移

`luna snapshot` 会把通过 `luna use` 纳入 luna 的所有包管理器（以及配置里的默认管理器；都未设置时退回自动探测的默认管理器）的已安装包导出到当前目录的 `luna-snapshot.toml`，也可以指定路径或使用 `-o -` 输出到标准输出。版本号会写进快照作为记录，恢复时按包名安装。

```toml
schema = 1
created_at = "2027-01-02T14:40:27+08:00"
luna_version = "0.1.5"
default = "pacman"
managers = ["pacman", "uv"]

[packages.pacman]
ripgrep = "14.1.0-1"

[packages.uv]
ruff = "0.17.8"
```

把快照文件复制到另一台机器后，在快照目录运行 `luna restore`（或指定文件路径）即可恢复：

- 按快照里的管理器分组生成各自的安装命令，全局包管理器（bun / npm / pnpm / yarn / mise / uv）会使用对应的全局安装参数。
- 默认跳过目标机器上已经安装的包，可用 `--force` 强制重新安装；目标机器缺少某个管理器时会提示并跳过它对应的包。
- 支持 `--dry-run` 预览命令和 `-y` 自动确认；其余交互确认、提权和历史记录行为与 `luna install` 一致。

## mise 工具管理

`luna mise` 是面向 mise 的独立命令组，封装常用的 mise 操作，同时复用 luna 的 `--dry-run`、确认、历史记录和 Catppuccin 输出风格；`luna i mise:...`、`luna list -m mise` 等通用命令仍然可用。

- `luna mise` / `luna mise status [--json]`：展示 mise 版本、命令路径、当前目录、配置文件（含是否已加载 / 未信任）、当前配置的工具及安装状态、任务、环境变量和锁文件。无子命令时默认执行状态摘要。
- `luna mise list`（别名 `ls`）：列出工具版本、请求、状态和配置来源；支持 `-c/--current`、`-g/--global`、`-i/--installed`，以及按工具名或版本前缀过滤（如 `luna mise ls --installed node`）和 `--json`。
- `luna mise search <关键词>`（别名 `s` / `find`）：搜索 mise 可安装的工具，支持 `--limit` 和 `--json`。
- `luna mise install [工具...]`（别名 `i`）：安装当前配置里的工具或指定版本；`use`（别名 `add`）会写入配置，`unuse` 移除配置请求，`uninstall`（别名 `rm` / `remove`）只移除安装不改配置。这些修改操作都支持 `--dry-run` 和 `-y`。
- `luna mise upgrade [工具...]`（别名 `up`）和 `luna mise outdated`（别名 `out`）：升级工具或检查可升级项，支持 `--bump`、`--global` 等 mise 选项；`outdated` 支持 `--json` 并遵循 luna 的 `outdated_ignore` 规则。
- `luna mise run <任务...>`（别名 `r`）：运行当前项目的 mise 任务，任务参数和 mise 任务选项会原样透传给 `mise run`；需要把 `--` 之后的参数全部交给任务时请显式使用 `--`。

所有修改类子命令都会先显示完整命令并在交互终端确认（`-y` 或配置 `auto_confirm` 可跳过确认），支持 `--dry-run` 预览。`luna mise` 不带子命令时只读，不会修改配置或安装工具。

## 当前目录项目管理（uv）

`luna project` 是面向当前目录的 uv 项目管理命令组，只封装 uv 项目相关操作，不替代 `luna i uv:...` 的全局工具安装：

- `luna project` / `luna project status`：展示项目名称、版本、描述、Python 要求、依赖 / 可选依赖 / 依赖组、`uv.lock`、`.venv` 和 uv 版本；支持 `--json`
- `luna project init [目录]`：封装 `uv init`，支持 `--lib`、`--app`、`--package`、`--bare`、`--name`、`-p/--python`、`--vcs` 等
- `luna project add` / `remove`：管理项目依赖（`-D/--dev`、`--group`、`--optional`、`-r/--requirements`、`--no-sync`、`-U/--upgrade`）
- `luna project sync`：同步环境与锁文件，支持 extras、依赖组、`--upgrade`、`--locked`、`--frozen`、`--no-install-project`
- `luna project lock`：更新 `uv.lock`，支持 `-U/--upgrade`、`-P/--upgrade-package`、`--check`
- `luna project run <命令...>`：通过 `uv run` 在项目环境中执行命令，命令参数原样透传
- `luna project tree`：查看依赖树，支持 `-d/--depth`、`--no-dev`、`--all-groups`、`--outdated`、`--show-sizes`、`--invert`
- `luna project version`：读取或修改项目版本（`--bump`、`--short`、`--no-sync`）
- `luna project upgrade [包...]`：升级全部或指定依赖（`uv sync --upgrade`）

会修改项目的子命令支持 `--dry-run` 预览底层 uv 命令，并在执行前确认（`-y/--yes` 或 `auto_confirm` 配置可跳过确认）。项目根目录通过向上查找 `pyproject.toml` / `uv.lock` 确定，因此可以在项目子目录中运行。若当前目录不是 uv 项目，会提示使用 `luna project init`。

## Skills 管理

`luna skills` 是独立于包管理器的命令组，用来管理 agent skills（[Agent Skills](https://agentskills.io/) 规范，每个 skill 是一个包含 `SKILL.md` 的目录），同时支持全局和项目级作用域：默认操作全局共享目录，使用 `-p/--project` 操作当前项目目录，`-g/--global` 明确指定全局；两个选项互斥，也可以放在 `luna skills` 父命令前（如 `luna skills -p list`）。

### 目录与锁文件

| 位置 | 全局（默认） | 当前项目（`-p/--project`） |
| --- | --- | --- |
| 共享 skills 目录 | `~/.agents/skills/`（可用 `LUNA_SKILLS_DIR` 覆盖） | `<当前目录>/.agents/skills/` |
| 锁文件 | `~/.agents/.skill-lock.json`（兼容 `npx skills` v3）；设置了 `XDG_STATE_HOME` 时默认 `$XDG_STATE_HOME/skills/.skill-lock.json`；可用 `LUNA_SKILLS_LOCK` 覆盖 | `<当前目录>/skills-lock.json`（兼容 `npx skills` v2） |

全局锁文件记录每个 skill 的来源类型、来源地址、`skillPath`、`skillFolderHash`、`commit`、`installedAt`、`updatedAt` 等信息；项目锁文件使用 `source`、`sourceType`、`sourceUrl`、`skillPath`、`computedHash`、`ref` 等兼容字段，版本号为 2。写回时会保留未知的顶层字段、`dismissed` 以及未知条目字段，可以和 `npx skills` 等其他工具共用同一个锁文件。项目级 skills 默认链接到项目内已经存在的 agent 目录（如 `.claude/skills`、`.opencode/skills`、`.codex/skills`），不会改动全局 `~/.claude/skills` 等目录。

### 支持的 Agent 目录

安装或链接 skill 时，默认只会在当前检测到的 agent 中创建软链接（通过 agent 配置目录的父目录是否存在来判断）。可以用 `--agent auto`、`--agent all`、`--agent none` 或具体名称控制目标，`--agent` 支持重复传入和逗号分隔。

| Agent | 名称 / 别名 | 全局 skills 目录 | 项目 skills 目录 |
| --- | --- | --- | --- |
| Claude Code | `claude-code` / `claude` | `~/.claude/skills/`（遵循 `CLAUDE_CONFIG_DIR`） | `.claude/skills/` |
| OpenCode | `opencode` / `agents` | `~/.config/opencode/skills/`（遵循 `XDG_CONFIG_HOME`） | `.opencode/skills/` |
| Codex | `codex` | `~/.codex/skills/`（遵循 `CODEX_HOME`） | `.codex/skills/` |
| Cursor | `cursor` | `~/.cursor/skills/` | `.cursor/skills/` |
| Gemini CLI | `gemini-cli` / `gemini` | `~/.gemini/skills/` | `.gemini/skills/` |
| GitHub Copilot | `github-copilot` / `copilot` | `~/.copilot/skills/` | `.github/skills/` |
| Cline | `cline` | `~/.cline/skills/` | `.cline/skills/` |
| Windsurf | `windsurf` | `~/.codeium/windsurf/skills/` | `.codeium/windsurf/skills/` |
| Hermes Agent | `hermes-agent` / `hermes` | `~/.hermes/skills/` | `.hermes/skills/` |

软链接指向共享目录中的 skill，因此更新或移除共享目录后所有 agent 都会同步看到变化。`luna skills rm` 和 `luna skills unlink` 只会删除指向共享目录的软链接，不会删除 agent 目录里独立安装的真实目录；遇到同名冲突时会保留原目录并提示。

### 子命令

| 子命令 | 说明 |
| --- | --- |
| `luna skills` / `luna skills list` | 列出指定作用域已安装的 skills：名称、版本、来源、已链接的 agent 和描述；支持 `--json`、`-p/--project`、`-g/--global`。空目录和缺少合法 `SKILL.md` 的无效项也会被容忍并标记出来 |
| `luna skills install <来源>` | 安装 skill（别名 `i`、`add`），详见下方；支持 `-p/--project` |
| `luna skills remove <名称...>` | 移除指定 skill 或 `--all` 移除全部（别名 `rm`、`uninstall`），同时清理软链接和锁文件记录；支持 `--dry-run`、`-y`、`--json`、`-p` |
| `luna skills update [名称...]` | 按来源分组检查并更新（别名 `up`、`upgrade`）：先用 `git ls-remote` 查询最新 commit，跳过没有变化的项，需要时浅克隆仓库并复制新版本；本地来源通过内容哈希检测变化；支持 `--check`、`--dry-run`、`-y`、`--json`、`-p` |
| `luna skills search <关键词>` | 调用 `https://skills.sh/api/search` 搜索（别名 `s`、`find`），支持 `--limit/-n`、`--json`、`--local`（配合 `-p` 可搜索当前项目已安装 skills）；网络超时或失败时降级为本地搜索并给出提示 |
| `luna skills info <名称>` | 显示路径、作用域、描述、来源、commit、安装 / 更新时间、已链接 agent 和文件列表；支持 `--json`、`-p`（别名 `show`） |
| `luna skills init <名称>` | 默认在全局共享目录创建 `SKILL.md` 模板；`-d/--description` 写入描述，`-p/--project` 创建到当前项目的 `.agents/skills/`，`--force` 覆盖已存在的 `SKILL.md` |
| `luna skills link <名称...>` | 为指定 skill 或 `--all` 创建 agent 软链接；支持 `--agent`、`--force`、`--dry-run`、`-p` |
| `luna skills unlink <名称...>` | 移除指定 skill 或 `--all` 的 agent 软链接，保留共享目录；支持 `--agent`、`--force`、`--dry-run`、`-p` |
| `luna skills sync` | 为全部已安装 skills 补齐 agent 软链接，并清理指向共享目录的失效链接（`--prune/--no-prune`，默认开启）；支持 `--agent`、`--force`、`--dry-run`、`-p` |
| `luna skills path` | 输出指定作用域的 skills 目录路径（走轻量快速路径，适合脚本使用；`-p` 输出当前项目目录） |

### 安装来源与选项

`luna skills install` 支持这些来源：

- GitHub 简写：`owner/repo`、`owner/repo/subpath`
- GitHub 链接：`https://github.com/owner/repo`、`https://github.com/owner/repo/tree/main/skills/foo`、`.../blob/main/skills/foo/SKILL.md`、`git@github.com:owner/repo.git`
- skills.sh 页面链接：`https://skills.sh/owner/repo/skill-name`
- 其他 Git 地址：`https://`、`http://`、`ssh://`、`git://`、`file://`（例如自托管仓库或本地测试仓库）
- 本地目录或 `SKILL.md` 文件路径

Git 下载通过 `git clone --depth 1` 执行，会沿用本机 git 配置（例如 `url.*.insteadOf` 代理设置），不额外硬编码代理地址。

常用选项：

| 选项 | 说明 |
| --- | --- |
| `-s, --skill <名称或模式>` | 只安装匹配的 skill，可重复或逗号分隔；支持 glob（如 `foo-*`）和 `*` |
| `--exclude <名称或模式>` | 跳过匹配的 skill，可重复或逗号分隔 |
| `--all` | 安装来源中的全部 skills（不能和 `--skill` 同时使用） |
| `--ref <ref>` | 指定 Git 分支、标签或 commit |
| `-l, --list` | 只列出来源中可用的 skills（包含无效项的校验信息），不安装 |
| `--force` | 覆盖已存在的同名 skill，并覆盖指向其他位置的软链接 |
| `-a, --agent <agent>` | 指定链接目标：`auto`（默认，已检测到的 agent）、`all`、`none` 或具体名称；支持重复和逗号分隔 |
| `--dry-run` | 只预览将要安装的 skills，不修改文件 |
| `-y, --yes` | 自动确认（`auto_confirm` 配置同样生效） |
| `--json` | 以 JSON 输出结果，方便脚本处理 |

安装流程会扫描来源中的 `SKILL.md`（跳过 `.git`、`node_modules` 等目录），解析 frontmatter 中的 `name` 和 `description`：`name` 必须符合小写字母、数字和连字符组成的规范且不超过 64 个字符，`description` 非空且不超过 1024 个字符；缺少 `name` 时会回退使用目录名并给出警告。确认后会把 skill 目录原子复制到共享目录，再创建 agent 软链接并更新锁文件。

如果来源中有多个 skills 且没有通过 `--skill` / `--all` / `--exclude` 明确选择，交互式终端会提供编号选择；非交互环境会报错并提示使用 `--skill` 或 `--all`。

### 相关环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LUNA_SKILLS_DIR` | `~/.agents/skills` | 覆盖共享 skills 目录 |
| `LUNA_SKILLS_LOCK` | 见上 | 覆盖 skills 锁文件路径 |
| `LUNA_SKILLS_GIT_TIMEOUT` | `120` | `git clone` 超时时间（秒） |
| `LUNA_SKILLS_LS_REMOTE_TIMEOUT` | `20` | `git ls-remote` 超时时间（秒） |
| `LUNA_SKILLS_SEARCH_TIMEOUT` | `15` | skills.sh 搜索超时时间（秒） |

`luna doctor` 也会检查全局 skills 目录、锁文件、检测到的 agent 目录以及失效的软链接；当前目录存在项目级 skills 目录或 `skills-lock.json` 时也会一并检查。`luna` 欢迎页会显示全局 / 项目 skills 数量和当前 uv 项目摘要。

## 支持的管理器

| 管理器 | 分类 | 说明 | 能力 |
| --- | --- | --- | --- |
| `pacman` | 系统 | Arch Linux 官方仓库 | 安装、卸载、搜索、刷新索引、升级、列表、信息、检查更新、清缓存 |
| `paru` / `yay` | AUR | Arch Linux AUR 助手（pacman 兼容） | 同 pacman；由助手自行处理提权 |
| `apt` | 系统 | Debian / Ubuntu | 安装、卸载、搜索、刷新索引、升级、列表、信息、检查更新、清缓存 |
| `dnf` | 系统 | Fedora / RHEL | 安装、卸载、搜索、刷新索引、升级、列表、信息、清缓存 |
| `brew` | 系统 | Homebrew | 安装、卸载、搜索、刷新索引、升级、列表、信息、检查更新、清缓存 |
| `flatpak` | 通用 | Flatpak 应用 | 安装、卸载、搜索、刷新元数据、升级、列表、信息、清缓存 |
| `snap` | 通用 | Snap 应用 | 安装、卸载、搜索、升级、列表、信息 |
| `bun` | JS | Bun（npm 兼容，搜索走 npm registry） | 安装、卸载、搜索、升级、列表、信息、检查更新、清缓存 |
| `npm` | JS | Node.js 包管理 | 安装、卸载、搜索、升级、列表、信息、检查更新、清缓存 |
| `pnpm` | JS | Node.js（pnpm） | 安装、卸载、搜索、升级、列表、信息、清缓存 |
| `yarn` | JS | Yarn（Node.js） | 安装、卸载、搜索、升级、列表、信息、清缓存 |
| `pipx` | Python | Python CLI 应用 | 安装、卸载、升级、列表、清缓存 |
| `uv` | Python | Python 工具（`uv tool`） | 安装、卸载、升级、列表、检查更新、清缓存 |
| `cargo` | Rust | Rust 二进制工具 | 安装、卸载、搜索、列表、信息 |
| `mise` | 版本管理 | 开发工具版本与环境管理 | 安装、卸载、搜索、升级、列表、信息、检查更新、清缓存 |

说明：

- 使用 `luna managers <管理器>`（如 `luna managers mise`）可以查看管理器路径、版本、状态、支持的操作和特性（全局安装、开发依赖、信任脚本、是否需要 root 等）。
- 对 JS 系管理器、`uv`、`mise`、`cargo`、`pipx`，`list` 列出的是全局安装的包 / 工具。
- `luna update` 只对支持刷新索引的管理器可用（pacman、paru、yay、apt、dnf、brew、flatpak）。
- `mise` 的 `info` 使用 `mise ls-remote` 展示可安装版本；`uv` 没有搜索和信息子命令，因此不支持 `search` / `info`。
- 搜索会缓存结果，所以 `luna search` 可能会显示稍旧的数据；使用 `--refresh` 强制重新搜索。
- `luna search --all <关键词>` 会并发搜索所有当前可用且支持搜索的管理器，按管理器分别限制 `--limit` 显示数量；某个管理器失败或超时会提示并跳过，不影响其他管理器的结果。

## 配置

配置文件位于 `~/.config/luna/config.toml`（遵循 `XDG_CONFIG_HOME`），首次运行 `luna use` 或 `luna config set` 时自动创建：

```toml
# luna 配置文件，可用 luna config 查看和修改
default = "pacman"
enabled = [
    "pacman",
    "uv",
    "mise",
]

[settings]
# 搜索缓存有效期（秒），0 表示禁用缓存
search_cache_ttl = 600
# luna search 默认显示的结果条数，0 表示不限制
search_limit = 30
# luna search 单个管理器的超时（秒），0 表示不限制
search_timeout = 15
# 检查可升级包的默认超时（秒），0 表示不限制
outdated_timeout = 15
# luna outdated 忽略的包（包名 或 管理器:包名，可用通配符）
outdated_ignore = []
# 执行修改操作前是否自动确认（相当于默认 -y）
auto_confirm = false
# 是否记录实际执行的底层命令历史
history_enabled = true
```

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `default` | 自动探测 | 默认包管理器 |
| `enabled` | `[]` | 已纳入 luna 的管理器列表（推荐用 `luna use` 管理，不能直接 `config set`） |
| `settings.search_cache_ttl` | `600` | 搜索缓存有效期（秒），`0` 表示禁用缓存 |
| `settings.search_limit` | `30` | `luna search` 默认显示的结果条数，`0` 表示不限制；`-n/--limit` 可临时覆盖 |
| `settings.search_timeout` | `15` | `luna search` 单个管理器搜索的超时（秒），`0` 表示不限制 |
| `settings.outdated_timeout` | `15` | `outdated` / 后台刷新检查单个管理器的超时（秒），`0` 表示不限制 |
| `settings.outdated_ignore` | `[]` | `luna outdated` 忽略的包列表，支持 `包名`、`管理器:包名` 以及 `*` / `?` 通配符 |
| `settings.auto_confirm` | `false` | 为 `true` 时，install / uninstall / upgrade / update / cache purge 以及 skills 的安装、移除、更新自动加上确认选项（相当于默认 `-y`） |
| `settings.history_enabled` | `true` | 是否记录实际执行的底层命令历史 |

`luna config` 显示当前配置；`luna config get <键>` 输出纯文本（`true` / `false`、逗号分隔的 `enabled` 等），适合脚本使用；`luna config set <键> <值>` 修改配置。配置项也可以带上 `settings.` 前缀，例如 `luna config get settings.search_limit`：

```bash
luna config get default
luna config set default pacman
luna config set search_cache_ttl 300
luna config set search_limit 20
luna config set search_timeout 20
luna config set outdated_timeout 30
luna config add outdated_ignore uv:luna
luna config add outdated_ignore npm:typescript npm:@types/*
luna config remove outdated_ignore uv:luna
luna config set outdated_ignore "uv:luna,npm:typescript"
luna config set auto_confirm true
luna config set history_enabled false
```

相关的环境变量：

| 变量 | 说明 |
| --- | --- |
| `LUNA_CONFIG_DIR` | 覆盖配置目录（默认 `~/.config/luna`） |
| `LUNA_CACHE_DIR` | 覆盖缓存目录（默认 `~/.cache/luna`） |
| `LUNA_STATE_DIR` | 覆盖状态目录（默认 `~/.local/state/luna`，存放操作历史） |
| `LUNA_SKILLS_DIR` | 覆盖全局 skills 共享目录（默认 `~/.agents/skills`） |
| `LUNA_SKILLS_LOCK` | 覆盖 skills 锁文件路径（默认 `~/.agents/.skill-lock.json`） |

## 缓存

luna 自己的缓存位于 `~/.cache/luna/`（遵循 `XDG_CACHE_HOME`）：

| 文件 / 目录 | 说明 |
| --- | --- |
| `search/` | 搜索缓存，有效期由 `search_cache_ttl` 控制 |
| `probe.json` | 可用管理器探测缓存（约 2 分钟） |
| `versions.json` | 管理器版本缓存（成功约 1 天，失败约 1 小时） |
| `outdated.json` | 最近一次 `luna outdated` 的检查结果，供 `--cached` 使用 |

- `luna cache` 按分类显示 luna 自身缓存占用（搜索条目数 / 过期数、探测、版本、更新检查的最近更新时间）和可清理的包管理器；`--json` 输出结构化数据
- `luna cache list` 查看搜索缓存条目及有效 / 已过期状态，支持 `-m/--manager` 按管理器过滤、`--expired` 只看已过期条目、`--json` 输出
- `luna cache clear [分类...]` 清空 luna 缓存，可只清理 `search` / `probe` / `versions` / `outdated`（支持逗号分隔或多个参数），默认 `all`；支持 `--dry-run` 预览和 `--json`
- `luna cache prune` 清理超过 `search_cache_ttl` 的搜索缓存、过期的探测和版本缓存条目，以及损坏或残留的临时文件；`outdated.json` 只清理损坏文件，有效结果保留给 `luna outdated --cached`；支持 `--dry-run` 和 `--json`
- `luna cache path [分类]` 输出缓存根目录（默认 `~/.cache/luna`）或指定分类的路径，走轻量快速路径
- `luna cache purge [管理器...]` 调用各个包管理器自己的缓存清理命令；不指定管理器或使用 `--all` 时清理全部当前可用且支持清理的管理器，也可以只指定几个（如 `luna cache purge pacman uv`）；支持 `--dry-run` 预览命令和 `-y` 跳过确认。某条命令失败时会提示并继续执行其余管理器的清理命令，最后再汇总失败
  - 例如 pacman：`sudo pacman -Sc --noconfirm`、apt：`sudo apt-get clean`、brew：`brew cleanup`、npm：`npm cache clean --force`、pnpm：`pnpm store prune`、yarn：`yarn cache clean`、bun：`bun pm cache rm`、uv：`uv cache clean`、mise：`mise cache clear`、pipx：`pipx cache purge`、flatpak：`sudo flatpak repair`、dnf：`sudo dnf clean all`
  - `cargo` 在稳定版没有手动清理全局缓存的命令（会自动清理未使用的缓存），`snap` 也没有内置缓存清理命令，因此这两个管理器不支持 `cache_clean`，会在 `luna cache` 中标注
- `luna managers --refresh` 可以忽略版本缓存重新探测管理器版本

## 性能与后台守护进程

luna 针对启动速度做了这些优化：

- 只输入 `luna`、`luna --version`、`luna version`、`luna config path`、`luna config get <键>`、`luna cache path [分类]`、`luna cache clear`、`luna daemon start/stop/run`、`luna skills path` 等高频路径走表驱动的轻量快速路径（`luna/fastpath.py`），不加载 Typer / Rich
- `luna managers` 首次探测时并行获取可用管理器的版本，之后使用版本缓存
- 普通命令按需只加载所需的命令模块和管理器适配器，查看帮助时才加载额外主题；`luna cache purge` 只加载当前可用管理器的适配器
- 管理器基类和命令执行器不再在导入时加载 Rich，后台守护进程和内部模块更轻量
- 可用性探测缓存减少欢迎页扫描 PATH 的开销
- 更新检查结果可以缓存并供 `--cached` 快速查看
- 查询类命令带超时保护，超时的管理器会被跳过并给出提示，不会卡住整个命令或留下子进程；`luna search --all` 会并发搜索各管理器，单个管理器的超时由 `search_timeout` 控制

如果希望缓存保持新鲜，可以启动可选的轻量后台守护进程：

```bash
luna daemon start              # 启动，默认每 1800 秒刷新一次
luna daemon start -i 600       # 自定义刷新间隔（秒，最小 30）
luna daemon status             # 查看运行状态和上次刷新结果
luna daemon refresh            # 立即在前台刷新一次
luna daemon log -n 10          # 查看日志
luna daemon stop               # 停止守护进程
```

守护进程默认不会自动启动，不启动也不影响正常使用；它只刷新本地缓存（可用性、版本和更新检查结果），如果某个管理器的检查超时或失败会跳过并记录在状态中，不会覆盖已有结果。所有状态文件位于状态目录（默认 `~/.local/state/luna/`，可用 `LUNA_STATE_DIR` 覆盖）：`daemon.json`、`daemon.log` 和 `history.jsonl`。

## 欢迎页与艺术字

只输入 `luna` 时会显示左对齐的简化欢迎页：figlet 生成的艺术字、版本号、当前默认管理器、已纳入管理器、可用管理器数量、全局 skills 数量、最近一次操作、当前目录的项目提示以及常用命令速查。终端较窄时会自动使用简短的 `luna` 标题并隐藏命令描述；艺术字使用 figlet 的 `ANSI Shadow` 字体生成，保存在 `src/luna/assets/banner.txt`，修改该文件即可更换启动艺术字。

`luna --help` 仍然展示完整命令列表和帮助信息。

## Shell 补全

```bash
luna --show-completion         # 查看当前 shell 的补全脚本
luna --install-completion      # 安装补全到当前 shell 配置
```

补全覆盖常用参数：`-m/--manager` 和 `luna use` 补全管理器名；`config get/set/add/remove` 补全配置项、布尔值、默认管理器和忽略规则；`cache list/clear/path` 补全缓存类型；`skills install/remove/update/link/unlink` 补全已安装 skills 和 agent 名称；`project add/remove/sync/lock/tree/upgrade/version` 补全当前项目依赖、依赖组、extras 和版本升级类型；`outdated --ignore` 补全可升级包。

## 开发

```bash
uv sync
uv run luna --help
# 或者直接运行模块
uv run python -m luna --help
# 打开交互式控制台
uv run luna tui
# 构建 wheel / sdist
uv build
```

TUI 代码位于 `src/luna/tui/`（`app.py` 里是 App 和几个模态框，`app.tcss` 里是 Catppuccin 样式），搜索的共用逻辑在 `src/luna/search.py`，命令行入口是 `src/luna/commands/tui.py`。快捷键集中在 `app.py` 的 `BINDINGS` 与 `HelpScreen` 中，界面配色和布局在 `app.tcss` 中。

## 发布

推送 `v*` 格式的标签（例如 `v0.1.5`）会触发 `.github/workflows/release.yml`：使用 `uv build` 构建 wheel 和 `.tar.gz` 源码包，检查两种产物都存在后上传到对应标签的 GitHub Release；如果 Release 已存在则会覆盖同名附件。
