# luna

![Built with OpenCode](assets/opencode-built-with-mocha.svg)

统一多个包管理器的命令行工具：用一个命令管理 pacman / apt / brew / npm / bun / uv / mise 等包管理器。使用 `uv` 管理项目，基于 `typer` 和 `rich` 构建，终端输出采用 Catppuccin 紫色系配色。

## 目录

- [特性](#特性)
- [安装](#安装)
- [快速开始](#快速开始)
- [命令一览](#命令一览)
- [支持的管理器](#支持的管理器)
- [配置](#配置)
- [缓存](#缓存)
- [性能与后台守护进程](#性能与后台守护进程)
- [欢迎页与艺术字](#欢迎页与艺术字)
- [Shell 补全](#shell-补全)
- [开发](#开发)
- [发布](#发布)

## 特性

- 用一个命令完成 `install` / `uninstall` / `search` / `update` / `upgrade` / `list` / `info` / `outdated` 等操作
- 更新检查支持 pacman / AUR 助手 / apt / brew / npm / bun / uv / mise，并可通过配置调整检查超时
- 搜索支持 `--all` 并发搜索所有可用且支持搜索的包管理器，统一表格展示管理器列并复用各自的搜索缓存
- 用 `管理器:包` 前缀临时指定包管理器，例如 `luna i bun:@scope/pkg@1.0.0 -g --trust`
- 支持 `uv`（uv tool）和 `mise`（版本/工具管理），`mise` 的带冒号标识符可原样透传
- 用 `luna use <管理器>` 把包管理器纳入 luna，并设为默认管理器
- 没有配置时自动探测系统中可用的包管理器（系统包管理器优先）
- 搜索、列表、更新检查和管理器详情等只读命令直接解析底层输出，展示为统一表格
- 搜索结果本地缓存（可配置有效期和显示上限），支持强制刷新
- 推送 `v*` 标签时自动通过 GitHub Actions 和 `uv build` 构建 wheel 与源码包并发布到 GitHub Release
- 统一管理所有包管理器的缓存：`luna cache purge` 会调用每个可用包管理器自己的缓存清理命令，也可以只清理指定管理器
- 记录实际执行过的底层命令历史，支持关键词过滤和 JSON 输出
- 所有会修改系统的命令都支持 `--dry-run` 预览将要执行的命令
- 在交互式终端中执行修改操作前会先确认（`-y` 或配置 `auto_confirm` 可跳过；非交互环境自动跳过）
- 需要 root 的系统包管理器自动使用 `sudo` / `doas`（已经是 root 时不加）；只读的 `info` 不会提权
- 只输入 `luna` 时展示左对齐的简化欢迎页，包含最近操作和当前项目提示；艺术字由 figlet 生成并保存在 `src/luna/assets/banner.txt`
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

# 查看操作历史
luna history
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
| `luna outdated` | `old` | 检查可升级的包，`--all` 检查所有可用的支持更新的管理器，`--cached` 使用缓存结果 |
| `luna history` | `hist` | 查看实际执行过的底层命令；支持 `--limit`、`--search`、`--json`、`--clear` |
| `luna version` | — | 显示 luna 版本（等价于 `luna --version`） |
| `luna daemon` | — | 查看后台守护进程状态；子命令 `start` / `stop` / `status` / `refresh` / `log` |
| `luna cache` | — | 显示缓存概况 |
| `luna cache list` | `ls` | 列出搜索缓存条目 |
| `luna cache clear` | `clean`, `rm` | 清空 luna 自己的全部缓存（搜索、探测、版本和更新检查） |
| `luna cache purge [管理器...]` | — | 调用各包管理器自己的缓存清理命令；不指定管理器时清理全部可用的 |
| `luna cache path` | — | 输出缓存目录路径 |
| `luna use [管理器]` | — | 纳入并设为默认；不带参数时显示当前配置 |
| `luna managers [管理器]` | `m` | 列出所有支持的包管理器；指定名称时查看单个管理器详情；`--refresh` 忽略版本缓存重新探测 |
| `luna config` | — | 显示当前配置 |
| `luna config get <键>` | — | 读取配置项（纯文本输出） |
| `luna config set <键> <值>` | — | 修改配置项 |
| `luna config path` | — | 输出配置文件路径 |
| `luna doctor` | — | 检查运行环境和包管理器可用性 |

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

在交互式终端中，`install`、`uninstall`、`upgrade`、`update` 和 `cache purge` 会先列出将要执行的命令并询问是否继续；输入 `y` 才会执行。使用 `-y` / `--yes` 或开启配置 `auto_confirm` 可跳过确认；`--dry-run` 和非交互环境（管道、脚本）不会询问。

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

### history 的行为

实际执行成功且真正调用底层管理器的命令会记录到状态目录的 `history.jsonl`（默认 `~/.local/state/luna/history.jsonl`）。`--dry-run`、`search` / `list` / `outdated` 等只读解析操作不会写入历史。可以通过 `luna config set history_enabled false` 关闭记录。

- `luna history -n 5` 查看最近 5 条；`-n 0` 查看全部
- `luna history -s pacman` 按关键词过滤命令
- `luna history --json` 每行输出一条 JSON，方便脚本处理
- `luna history --clear` 清空历史；记录关闭时也会给出提示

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
| `settings.auto_confirm` | `false` | 为 `true` 时，install / uninstall / upgrade / update / cache purge 自动加上确认选项（相当于默认 `-y`） |
| `settings.history_enabled` | `true` | 是否记录实际执行的底层命令历史 |

`luna config` 显示当前配置；`luna config get <键>` 输出纯文本（`true` / `false`、逗号分隔的 `enabled` 等），适合脚本使用；`luna config set <键> <值>` 修改配置。配置项也可以带上 `settings.` 前缀，例如 `luna config get settings.search_limit`：

```bash
luna config get default
luna config set default pacman
luna config set search_cache_ttl 300
luna config set search_limit 20
luna config set search_timeout 20
luna config set outdated_timeout 30
luna config set auto_confirm true
luna config set history_enabled false
```

相关的环境变量：

| 变量 | 说明 |
| --- | --- |
| `LUNA_CONFIG_DIR` | 覆盖配置目录（默认 `~/.config/luna`） |
| `LUNA_CACHE_DIR` | 覆盖缓存目录（默认 `~/.cache/luna`） |
| `LUNA_STATE_DIR` | 覆盖状态目录（默认 `~/.local/state/luna`，存放操作历史） |

## 缓存

luna 自己的缓存位于 `~/.cache/luna/`（遵循 `XDG_CACHE_HOME`）：

| 文件 / 目录 | 说明 |
| --- | --- |
| `search/` | 搜索缓存，有效期由 `search_cache_ttl` 控制 |
| `probe.json` | 可用管理器探测缓存（约 2 分钟） |
| `versions.json` | 管理器版本缓存（成功约 1 天，失败约 1 小时） |
| `outdated.json` | 最近一次 `luna outdated` 的检查结果，供 `--cached` 使用 |

- `luna cache` 查看 luna 自身缓存概况和可清理的包管理器，`luna cache list` 查看搜索缓存条目
- `luna cache clear` 清空 luna 的全部缓存（搜索、探测、版本和更新检查）
- `luna cache purge [管理器...]` 调用各个包管理器自己的缓存清理命令；不指定管理器或使用 `--all` 时清理全部当前可用且支持清理的管理器，也可以只指定几个（如 `luna cache purge pacman uv`）；支持 `--dry-run` 预览命令和 `-y` 跳过确认。某条命令失败时会提示并继续执行其余管理器的清理命令，最后再汇总失败
  - 例如 pacman：`sudo pacman -Sc --noconfirm`、apt：`sudo apt-get clean`、brew：`brew cleanup`、npm：`npm cache clean --force`、pnpm：`pnpm store prune`、yarn：`yarn cache clean`、bun：`bun pm cache rm`、uv：`uv cache clean`、mise：`mise cache clear`、pipx：`pipx cache purge`、flatpak：`sudo flatpak repair`、dnf：`sudo dnf clean all`
  - `cargo` 在稳定版没有手动清理全局缓存的命令（会自动清理未使用的缓存），`snap` 也没有内置缓存清理命令，因此这两个管理器不支持 `cache_clean`，会在 `luna cache` 中标注
- `luna managers --refresh` 可以忽略版本缓存重新探测管理器版本

## 性能与后台守护进程

luna 针对启动速度做了这些优化：

- 只输入 `luna`、`luna --version`、`luna version`、`luna config path`、`luna config get <键>`、`luna cache path`、`luna cache clear`、`luna daemon start/stop/run` 等高频路径走轻量快速路径，不加载 Typer / Rich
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

只输入 `luna` 时会显示左对齐的简化欢迎页：figlet 生成的艺术字、版本号、当前默认管理器、已纳入管理器、可用管理器数量、最近一次操作、当前目录的项目提示以及常用命令速查。终端较窄时会自动使用简短的 `luna` 标题并隐藏命令描述；艺术字使用 figlet 的 `ANSI Shadow` 字体生成，保存在 `src/luna/assets/banner.txt`，修改该文件即可更换启动艺术字。

`luna --help` 仍然展示完整命令列表和帮助信息。

## Shell 补全

```bash
luna --show-completion         # 查看当前 shell 的补全脚本
luna --install-completion      # 安装补全到当前 shell 配置
```

## 开发

```bash
uv sync
uv run luna --help
# 或者直接运行模块
uv run python -m luna --help
# 构建 wheel / sdist
uv build
```

## 发布

推送 `v*` 格式的标签（例如 `v0.1.4`）会触发 `.github/workflows/release.yml`：使用 `uv build` 构建 wheel 和 `.tar.gz` 源码包，检查两种产物都存在后上传到对应标签的 GitHub Release；如果 Release 已存在则会覆盖同名附件。
