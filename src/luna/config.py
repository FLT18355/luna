"""luna 的配置读写，配置文件位于 ~/.config/luna/config.toml。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from luna.errors import LunaError
from luna.ignore import normalize_rule
from luna.paths import config_dir

DEFAULT_SEARCH_CACHE_TTL = 600
DEFAULT_SEARCH_LIMIT = 30
DEFAULT_SEARCH_TIMEOUT = 15
DEFAULT_OUTDATED_TIMEOUT = 15
DEFAULT_OUTDATED_IGNORE: tuple[str, ...] = ()
DEFAULT_AUTO_CONFIRM = False
DEFAULT_HISTORY_ENABLED = True

INT_KEYS = ("search_cache_ttl", "search_limit", "search_timeout", "outdated_timeout")
BOOL_KEYS = ("auto_confirm", "history_enabled")
LIST_KEYS = ("enabled", "outdated_ignore")

CONFIG_KEYS = (
    "default",
    "enabled",
    *INT_KEYS,
    "outdated_ignore",
    *BOOL_KEYS,
)
SETTABLE_KEYS = (
    "default",
    *INT_KEYS,
    "outdated_ignore",
    *BOOL_KEYS,
)
SETTINGS_KEYS = (
    *INT_KEYS,
    "outdated_ignore",
    *BOOL_KEYS,
)

CONFIG_COMMENTS = {
    "default": "# 默认包管理器（推荐用 luna use 或 luna config set default 修改）",
    "enabled": "# 已纳入 luna 的管理器列表（推荐用 luna use 管理）",
    "search_cache_ttl": "# 搜索缓存有效期（秒），0 表示禁用缓存",
    "search_limit": "# luna search 默认显示的结果条数，0 表示不限制",
    "search_timeout": "# luna search 单个管理器的超时（秒），0 表示不限制",
    "outdated_timeout": "# 检查可升级包的默认超时（秒），0 表示不限制",
    "outdated_ignore": "# luna outdated 忽略的包（包名 或 管理器:包名，可用通配符）",
    "auto_confirm": "# 执行修改操作前是否自动确认（相当于默认 -y）",
    "history_enabled": "# 是否记录实际执行的底层命令历史",
}


@dataclass
class Config:
    default: str | None = None
    enabled: list[str] = field(default_factory=list)
    search_cache_ttl: int = DEFAULT_SEARCH_CACHE_TTL
    search_limit: int = DEFAULT_SEARCH_LIMIT
    search_timeout: int = DEFAULT_SEARCH_TIMEOUT
    outdated_timeout: int = DEFAULT_OUTDATED_TIMEOUT
    outdated_ignore: list[str] = field(default_factory=list)
    auto_confirm: bool = DEFAULT_AUTO_CONFIRM
    history_enabled: bool = DEFAULT_HISTORY_ENABLED

    def enable(self, name: str) -> None:
        if name not in self.enabled:
            self.enabled.append(name)

    def disable(self, name: str) -> None:
        if name in self.enabled:
            self.enabled.remove(name)
        if self.default == name:
            self.default = None


def config_path() -> Path:
    return config_dir() / "config.toml"


def _read_int(settings: dict[str, object], key: str, default: int) -> int:
    value = settings.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return default
    return value


def _read_bool(settings: dict[str, object], key: str, default: bool) -> bool:
    value = settings.get(key, default)
    return value if isinstance(value, bool) else default


def parse_bool(value: str) -> bool:
    """解析配置里的布尔值写法。"""
    text = value.strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise LunaError(f"无法将 {value!r} 解析为布尔值（可用：true / false）。")


def _read_rules(settings: dict[str, object], key: str) -> list[str]:
    """读取列表型配置，忽略无效条目而不是让整个配置加载失败。"""
    value = settings.get(key, [])
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    rules: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            continue
        try:
            rule = normalize_rule(item)
        except LunaError:
            continue
        if rule not in rules:
            rules.append(rule)
    return rules


def normalize_config_key(key: str) -> str:
    """允许配置项带 settings. 前缀，例如 settings.search_limit。"""
    if key.startswith("settings."):
        candidate = key[len("settings.") :]
        if candidate in SETTINGS_KEYS:
            return candidate
    return key


def config_value(
    config: Config,
    key: str,
    *,
    detect_default: Callable[[], str] | None = None,
) -> str:
    """把配置项转换成 config get 输出的纯文本；快速路径也会复用这里。"""
    key = normalize_config_key(key)
    if key == "default":
        if config.default:
            return config.default
        if detect_default is not None:
            return detect_default()
        try:
            from luna.registry import resolve_default

            return resolve_default()
        except LunaError:
            return ""
    if key in LIST_KEYS:
        return ",".join(getattr(config, key))
    if key in INT_KEYS:
        return str(getattr(config, key))
    if key in BOOL_KEYS:
        return "true" if getattr(config, key) else "false"
    raise LunaError(f"未知的配置项：{key}（支持：{', '.join(CONFIG_KEYS)}）")


def load_config() -> Config:
    path = config_path()
    if not path.exists():
        return Config()

    import tomllib

    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise LunaError(f"无法读取配置文件 {path}：{exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise LunaError(f"配置文件格式有误 {path}：{exc}") from exc

    settings = data.get("settings")
    if not isinstance(settings, dict):
        settings = {}

    raw_enabled = data.get("enabled", [])
    enabled: list[str] = []
    if isinstance(raw_enabled, list):
        for item in raw_enabled:
            if isinstance(item, str) and item and item not in enabled:
                enabled.append(item)

    raw_default = data.get("default")
    default = raw_default if isinstance(raw_default, str) and raw_default else None

    return Config(
        default=default,
        enabled=enabled,
        search_cache_ttl=_read_int(settings, "search_cache_ttl", DEFAULT_SEARCH_CACHE_TTL),
        search_limit=_read_int(settings, "search_limit", DEFAULT_SEARCH_LIMIT),
        search_timeout=_read_int(settings, "search_timeout", DEFAULT_SEARCH_TIMEOUT),
        outdated_timeout=_read_int(settings, "outdated_timeout", DEFAULT_OUTDATED_TIMEOUT),
        outdated_ignore=_read_rules(settings, "outdated_ignore"),
        auto_confirm=_read_bool(settings, "auto_confirm", DEFAULT_AUTO_CONFIRM),
        history_enabled=_read_bool(settings, "history_enabled", DEFAULT_HISTORY_ENABLED),
    )


def save_config(config: Config) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    data: dict[str, object] = {}
    if config.default:
        data["default"] = config.default
    data["enabled"] = config.enabled
    data["settings"] = {
        "search_cache_ttl": config.search_cache_ttl,
        "search_limit": config.search_limit,
        "search_timeout": config.search_timeout,
        "outdated_timeout": config.outdated_timeout,
        "outdated_ignore": config.outdated_ignore,
        "auto_confirm": config.auto_confirm,
        "history_enabled": config.history_enabled,
    }

    try:
        import tomli_w

        body = tomli_w.dumps(data)
        lines = ["# luna 配置文件，可用 luna config 查看和修改"]
        for line in body.splitlines():
            for key, comment in CONFIG_COMMENTS.items():
                if line.startswith(f"{key} ="):
                    lines.append(comment)
                    break
            lines.append(line)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as exc:
        raise LunaError(f"无法写入配置文件 {path}：{exc}") from exc
    return path
