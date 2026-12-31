"""当前目录 uv 项目的轻量探测与信息读取（只依赖标准库，喵~）。

供 ``luna project`` 命令和欢迎页复用，不会触发任何 uv 子进程。
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


class UvProjectError(ValueError):
    """项目文件无法解析时抛出的错误。"""


@dataclass
class UvProject:
    """一个 uv 项目的基本信息。"""

    root: Path
    pyproject: Path
    name: str = ""
    version: str = ""
    description: str = ""
    requires_python: str = ""
    dependencies: list[str] = field(default_factory=list)
    optional_dependencies: dict[str, list[str]] = field(default_factory=dict)
    dependency_groups: dict[str, list[str]] = field(default_factory=dict)
    build_backend: str = ""
    lock_file: Path | None = None
    has_lock: bool = False
    lock_packages: int | None = None
    lock_version: int | None = None
    python_version: str = ""
    venv: Path | None = None
    has_venv: bool = False
    venv_python: str = ""

    @property
    def is_package(self) -> bool:
        """是否配置了构建后端（可以构建 / 安装为包）。"""
        return bool(self.build_backend)


def find_project_root(start: Path | None = None) -> Path | None:
    """从当前目录向上查找最近的 pyproject.toml / uv.lock 所在目录。"""
    try:
        current = (start or Path.cwd()).resolve()
    except OSError:
        return None
    for directory in (current, *current.parents):
        try:
            if (directory / "pyproject.toml").is_file() or (
                directory / "uv.lock"
            ).is_file():
                return directory
        except OSError:
            continue
    return None


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _group_map(value: object) -> dict[str, list[str]]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, list[str]] = {}
    for key, items in value.items():
        if isinstance(key, str):
            cleaned = _string_list(items)
            if cleaned:
                result[key] = cleaned
    return result


def _read_pyvenv_version(venv: Path) -> str:
    config = venv / "pyvenv.cfg"
    try:
        lines = config.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    values: dict[str, str] = {}
    for line in lines:
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip().lower()] = value.strip()
    return values.get("version_info") or values.get("version") or ""


def load_uv_project(root: Path | None = None) -> UvProject:
    """读取一个 uv 项目的信息；pyproject.toml 格式错误时抛出 UvProjectError。"""
    project_root = (root or Path.cwd()).resolve()
    pyproject = project_root / "pyproject.toml"
    data: dict[str, object] = {}
    if pyproject.exists():
        try:
            raw = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise UvProjectError(f"无法读取 {pyproject}：{exc}") from exc
        if isinstance(raw, dict):
            data = raw

    project_section = data.get("project")
    project_info = project_section if isinstance(project_section, dict) else {}
    build_section = data.get("build-system")
    build_info = build_section if isinstance(build_section, dict) else {}

    def project_text(key: str) -> str:
        value = project_info.get(key)
        return value if isinstance(value, str) else ""

    name = project_text("name") or project_root.name
    version = project_text("version")
    description = project_text("description")
    requires_python = project_text("requires-python")
    dependencies = _string_list(project_info.get("dependencies"))
    optional_dependencies = _group_map(project_info.get("optional-dependencies"))
    dependency_groups = _group_map(data.get("dependency-groups"))
    build_backend_value = build_info.get("build-backend")
    build_backend = (
        build_backend_value if isinstance(build_backend_value, str) else ""
    )

    lock_file = project_root / "uv.lock"
    has_lock = lock_file.is_file()
    lock_packages: int | None = None
    lock_version: int | None = None
    if has_lock:
        try:
            lock_data = tomllib.loads(lock_file.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            pass
        else:
            packages = lock_data.get("package")
            if isinstance(packages, list):
                lock_packages = len(packages)
            version_value = lock_data.get("version")
            if isinstance(version_value, int):
                lock_version = version_value

    python_version = ""
    python_file = project_root / ".python-version"
    try:
        if python_file.is_file():
            python_version = python_file.read_text(
                encoding="utf-8", errors="replace"
            ).strip().splitlines()[0]
    except (OSError, IndexError):
        python_version = ""

    venv = project_root / ".venv"
    has_venv = venv.is_dir()
    venv_python = _read_pyvenv_version(venv) if has_venv else ""

    return UvProject(
        root=project_root,
        pyproject=pyproject,
        name=name,
        version=version,
        description=description,
        requires_python=requires_python,
        dependencies=dependencies,
        optional_dependencies=optional_dependencies,
        dependency_groups=dependency_groups,
        build_backend=build_backend,
        lock_file=lock_file if has_lock else None,
        has_lock=has_lock,
        lock_packages=lock_packages,
        lock_version=lock_version,
        python_version=python_version,
        venv=venv if has_venv else None,
        has_venv=has_venv,
        venv_python=venv_python,
    )


def detect_uv_project(start: Path | None = None) -> UvProject | None:
    """查找并读取当前目录所属的 uv 项目；找不到或 parse 失败返回 None。"""
    root = find_project_root(start)
    if root is None:
        return None
    try:
        return load_uv_project(root)
    except UvProjectError:
        return None


def short_project_summary(project: UvProject) -> str:
    """给欢迎页用的一行简短项目摘要（喵~）。"""
    parts: list[str] = ["uv 项目"]
    if project.version:
        parts.append(f"v{project.version}")
    if project.requires_python:
        parts.append(f"Python {project.requires_python}")
    parts.append(f"{len(project.dependencies)} 个依赖")
    if project.has_lock:
        lock_part = (
            f"uv.lock（{project.lock_packages} 个包）"
            if project.lock_packages is not None
            else "uv.lock"
        )
        parts.append(lock_part)
    else:
        parts.append("未锁定")
    return " · ".join(parts)
