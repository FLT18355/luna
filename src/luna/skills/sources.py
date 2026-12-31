"""skills 来源解析、下载与 SKILL.md 发现。"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from luna.errors import LunaError
from luna.skills.frontmatter import SkillFormatError, SkillMeta, read_skill_meta

# 发现 SKILL.md 时跳过的大目录 / 元数据目录
SKIP_DIRS = {
    ".git",
    ".github",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "target",
    "vendor",
    ".next",
    ".nuxt",
    ".cache",
    ".tox",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "site-packages",
    "coverage",
}
MAX_DISCOVERY_DEPTH = 6

_GITHUB_SHORTHAND = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9_.-]*)/([A-Za-z0-9_.-]+)(?:/(.+))?$"
)
_GITHUB_SSH = re.compile(
    r"^git@github\.com:([^/]+)/([^/]+?)(?:\.git)?/?$"
)


@dataclass
class Source:
    """解析后的 skills 来源。"""

    raw: str
    kind: str  # github / git / local
    source: str
    url: str
    subpath: str | None = None
    ref: str | None = None
    skill_hint: str | None = None

    @property
    def source_type(self) -> str:
        return self.kind

    @property
    def display(self) -> str:
        return self.source + (f"/{self.subpath}" if self.subpath else "")


@dataclass
class SourceTree:
    """物化后的来源目录（远程来源位于临时目录，离开上下文自动清理）。"""

    root: Path
    commit: str = ""
    is_local: bool = False
    ref: str | None = None


@dataclass
class DiscoveredSkill:
    directory: Path
    rel_dir: str
    skill_file: str
    meta: SkillMeta | None = None
    error: str = ""

    @property
    def rel_skill_path(self) -> str:
        if self.rel_dir:
            return f"{self.rel_dir}/{self.skill_file}"
        return self.skill_file

    @property
    def name(self) -> str:
        if self.meta is not None:
            return self.meta.name
        return self.directory.name

    @property
    def valid(self) -> bool:
        return self.meta is not None and not self.error


def _strip_suffix_repo(value: str) -> str:
    return value.removesuffix(".git")


def _parse_github_like(text: str, ref: str | None) -> Source | None:
    if "github.com/" in text:
        prefix, rest = text.split("github.com/", 1)
        rest = rest.split("?", 1)[0].split("#", 1)[0].strip("/")
        parts = [part for part in rest.split("/") if part]
        if len(parts) < 2:
            return None
        owner, repo = parts[0], _strip_suffix_repo(parts[1])
        if not owner or not repo:
            return None
        subpath: str | None = None
        url_ref: str | None = None
        if len(parts) >= 4 and parts[2] in {"tree", "blob"}:
            url_ref = parts[3]
            remainder = parts[4:]
            if parts[2] == "blob" and remainder and remainder[-1].lower() == "skill.md":
                remainder = remainder[:-1]
            subpath = "/".join(remainder) or None
        if prefix.startswith(("git@", "ssh://")) and url_ref is None:
            clone_url = text
        else:
            clone_url = f"https://github.com/{owner}/{repo}.git"
        return Source(
            raw=text,
            kind="github",
            source=f"{owner}/{repo}",
            url=clone_url,
            subpath=subpath,
            ref=ref or url_ref,
        )
    match = _GITHUB_SSH.match(text)
    if match:
        owner, repo = match.group(1), _strip_suffix_repo(match.group(2))
        return Source(
            raw=text,
            kind="github",
            source=f"{owner}/{repo}",
            url=f"https://github.com/{owner}/{repo}.git",
            ref=ref,
        )
    return None


def parse_source(raw: str, *, ref: str | None = None) -> Source:
    """解析 GitHub 简写、GitHub URL、Git 地址或本地路径。"""
    text = raw.strip()
    if not text:
        raise LunaError(
            "请提供 skills 来源，例如：luna skills add owner/repo 或本地目录路径。"
        )

    # 1. 已存在的本地路径优先于 GitHub 简写
    path = Path(text).expanduser()
    try:
        exists = path.exists()
    except OSError:
        exists = False
    if exists:
        resolved = path.resolve()
        if resolved.is_file():
            if resolved.name.lower() != "skill.md":
                raise LunaError("本地来源如果是文件，必须是 SKILL.md。")
            resolved = resolved.parent
        if not resolved.is_dir():
            raise LunaError(f"本地来源不是目录：{resolved}")
        return Source(
            raw=text,
            kind="local",
            source=str(resolved),
            url=str(resolved),
            ref=ref,
        )

    # 2. skills.sh 网页链接（owner/repo/skill）
    if "://" in text:
        parsed = urllib.parse.urlparse(text)
        if parsed.netloc.lower().endswith("skills.sh"):
            parts = [part for part in parsed.path.split("/") if part]
            if len(parts) >= 3:
                owner, repo, skill = parts[0], parts[1], parts[2]
                return Source(
                    raw=text,
                    kind="github",
                    source=f"{owner}/{repo}",
                    url=f"https://github.com/{owner}/{repo}.git",
                    ref=ref,
                    skill_hint=skill,
                )

    # 3. GitHub URL / SSH 形式
    github = _parse_github_like(text, ref)
    if github is not None:
        return github

    # 4. GitHub 简写 owner/repo[/subpath]
    match = _GITHUB_SHORTHAND.match(text)
    if match and "://" not in text and not text.startswith("git@"):
        owner = match.group(1)
        repo = _strip_suffix_repo(match.group(2))
        subpath = match.group(3).strip("/") if match.group(3) else None
        return Source(
            raw=text,
            kind="github",
            source=f"{owner}/{repo}",
            url=f"https://github.com/{owner}/{repo}.git",
            subpath=subpath,
            ref=ref,
        )

    # 5. 其它 Git 地址（包括用于本地测试 / 自托管的 file:// 仓库）
    if text.startswith(
        ("git@", "ssh://", "git://", "http://", "https://", "file://")
    ):
        return Source(
            raw=text,
            kind="git",
            source=_strip_suffix_repo(text),
            url=text,
            ref=ref,
        )

    raise LunaError(
        f"无法识别的 skills 来源：{raw}（支持 owner/repo、GitHub 链接、Git 地址或本地目录）"
    )


def _require_git() -> None:
    if shutil.which("git") is None:
        raise LunaError(
            "未找到 git，无法从远程获取 skills；请先安装 git，或改用本地目录安装。"
        )


def _git_timeout(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return default


def _run_git(
    argv: list[str],
    *,
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise LunaError("未找到 git，请先安装 git。") from exc
    except subprocess.TimeoutExpired as exc:
        raise LunaError(f"git 命令执行超时（{timeout:g} 秒）：{' '.join(argv[1:4])}") from exc


def _git_error_detail(completed: subprocess.CompletedProcess[str]) -> str:
    text = (completed.stderr or completed.stdout or "").strip()
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return f"退出码 {completed.returncode}"
    detail = "；".join(lines[-3:])
    return detail if len(detail) <= 400 else detail[-400:]


def _clone_repo(url: str, dest: Path, ref: str | None) -> str:
    _require_git()
    timeout = _git_timeout("LUNA_SKILLS_GIT_TIMEOUT", 120.0)
    argv = ["git", "clone", "--depth", "1", "--no-tags", "--quiet"]
    if ref:
        argv.extend(["--branch", ref])
    argv.extend([url, str(dest)])
    completed = _run_git(argv, timeout=timeout)
    if completed.returncode != 0 and ref and re.fullmatch(r"[0-9a-fA-F]{7,40}", ref):
        # --branch 不接受任意 commit SHA，退回到 init + fetch
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
        steps = [
            ["git", "init", "--quiet", str(dest)],
            ["git", "-C", str(dest), "remote", "add", "origin", url],
            ["git", "-C", str(dest), "fetch", "--depth", "1", "--quiet", "origin", ref],
            ["git", "-C", str(dest), "checkout", "--quiet", "FETCH_HEAD"],
        ]
        for step in steps:
            result = _run_git(step, timeout=timeout)
            if result.returncode != 0:
                raise LunaError(
                    f"无法获取 skills 来源 {url}：{_git_error_detail(result)}"
                )
    elif completed.returncode != 0:
        raise LunaError(f"无法获取 skills 来源 {url}：{_git_error_detail(completed)}")

    head = _run_git(
        ["git", "-C", str(dest), "rev-parse", "HEAD"], timeout=20.0
    )
    if head.returncode != 0:
        raise LunaError(f"无法读取来源版本：{_git_error_detail(head)}")
    return head.stdout.strip()


def git_latest_commit(url: str, ref: str | None = None) -> str:
    """查询远程最新 commit（用于 update 检查）。"""
    _require_git()
    timeout = _git_timeout("LUNA_SKILLS_LS_REMOTE_TIMEOUT", 20.0)
    asked_ref = ref or "HEAD"
    candidates = [asked_ref]
    if ref and not ref.startswith("refs/"):
        candidates = [ref, f"refs/heads/{ref}", f"refs/tags/{ref}"]

    lines: list[str] = []
    last_error: subprocess.CompletedProcess[str] | None = None
    for pattern in candidates:
        completed = _run_git(
            ["git", "ls-remote", "--quiet", url, pattern], timeout=timeout
        )
        last_error = completed
        if completed.returncode != 0:
            raise LunaError(
                f"无法检查远程更新 {url}：{_git_error_detail(completed)}"
            )
        lines = [line for line in completed.stdout.splitlines() if line.strip()]
        if lines:
            break
    if not lines:
        if last_error is not None and last_error.returncode != 0:
            raise LunaError(
                f"无法检查远程更新 {url}：{_git_error_detail(last_error)}"
            )
        raise LunaError(f"找不到远程引用 {asked_ref}：{url}")

    # 附注标签会有 ^{} 的剥离行，优先取它指向的 commit
    peeled = [line for line in lines if line.rstrip().endswith("^{}")]
    chosen = peeled[0] if peeled else lines[0]
    sha = chosen.split()[0]
    if not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise LunaError(f"远程返回了无法识别的版本标识：{chosen}")
    return sha


def git_tree_hash(root: Path, rel_dir: str) -> str:
    """取 Git 仓库中某个子目录的 tree hash（与 skills CLI 的 skillFolderHash 接近）。"""
    try:
        spec = f"HEAD:{rel_dir}" if rel_dir else "HEAD^{tree}"
        completed = _run_git(
            ["git", "-C", str(root), "rev-parse", spec], timeout=10.0
        )
    except LunaError:
        return ""
    if completed.returncode != 0:
        return ""
    value = completed.stdout.strip()
    return value if re.fullmatch(r"[0-9a-fA-F]{40,64}", value) else ""


def compute_folder_hash(directory: Path) -> str:
    """计算 skill 目录的内容哈希（用于本地来源的变更检测）。"""
    entries: list[tuple[str, bytes]] = []
    if not directory.is_dir():
        return ""
    for current, dirs, files in os.walk(directory):
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in {".git", "node_modules", "__pycache__"}
        )
        current_path = Path(current)
        for filename in sorted(files):
            file_path = current_path / filename
            rel = file_path.relative_to(directory).as_posix()
            try:
                if file_path.is_symlink():
                    data = os.readlink(file_path).encode("utf-8")
                else:
                    data = file_path.read_bytes()
            except OSError:
                continue
            entries.append((rel, data.replace(b"\r\n", b"\n")))
    entries.sort(key=lambda item: item[0].encode("utf-8"))
    digest = hashlib.sha256()
    for rel, data in entries:
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\0")
        digest.update(data)
    return digest.hexdigest()


def skill_folder_hash(tree: SourceTree, candidate: DiscoveredSkill) -> str:
    """获取一个候选 skill 的版本哈希。"""
    if not tree.is_local:
        tree_hash = git_tree_hash(tree.root, candidate.rel_dir)
        if tree_hash:
            return tree_hash
    return compute_folder_hash(candidate.directory)


@contextmanager
def materialize_source(
    source: Source, *, ref: str | None = None
) -> Iterator[SourceTree]:
    """把来源物化到本地临时目录（本地路径直接使用原目录）。"""
    if source.kind == "local":
        root = Path(source.url)
        if not root.is_dir():
            raise LunaError(f"本地 skills 来源不存在：{root}")
        yield SourceTree(root=root, commit="", is_local=True, ref=None)
        return

    with tempfile.TemporaryDirectory(prefix="luna-skills-") as tmp:
        dest = Path(tmp) / "repo"
        effective_ref = ref or source.ref
        commit = _clone_repo(source.url, dest, effective_ref)
        yield SourceTree(
            root=dest,
            commit=commit,
            is_local=False,
            ref=effective_ref,
        )


def _make_candidate(
    directory: Path, *, repo_root: Path, skill_file: str
) -> DiscoveredSkill:
    try:
        rel_dir = directory.relative_to(repo_root).as_posix()
    except ValueError:
        rel_dir = ""
    if rel_dir == ".":
        rel_dir = ""
    try:
        meta: SkillMeta | None = read_skill_meta(directory)
        error = ""
    except SkillFormatError as exc:
        meta = None
        error = str(exc)
    return DiscoveredSkill(
        directory=directory,
        rel_dir=rel_dir,
        skill_file=skill_file,
        meta=meta,
        error=error,
    )


def _has_root_skill(root: Path) -> str | None:
    if not root.is_dir():
        return None
    try:
        entries = list(root.iterdir())
    except OSError:
        return None
    direct = root / "SKILL.md"
    if direct.is_file():
        return "SKILL.md"
    for entry in entries:
        if entry.is_file() and entry.name.lower() == "skill.md":
            return entry.name
    return None


def scan_skills(base: Path, *, repo_root: Path) -> list[DiscoveredSkill]:
    """扫描 base 下的 SKILL.md；如果 base 自身就是 skill，只返回它。"""
    root_skill = _has_root_skill(base)
    if root_skill is not None:
        return [_make_candidate(base, repo_root=repo_root, skill_file=root_skill)]

    candidates: list[DiscoveredSkill] = []
    base = base.resolve()
    for current, dirs, files in os.walk(base):
        current_path = Path(current)
        try:
            depth = len(current_path.relative_to(base).parts)
        except ValueError:
            depth = 0
        if depth >= MAX_DISCOVERY_DEPTH:
            dirs[:] = []
        else:
            dirs[:] = sorted(
                name
                for name in dirs
                if name not in SKIP_DIRS
                and not (current_path / name).is_symlink()
            )
        skill_file = next(
            (name for name in files if name.lower() == "skill.md"), None
        )
        if skill_file is None:
            continue
        candidate = _make_candidate(
            current_path,
            repo_root=repo_root.resolve(),
            skill_file=skill_file,
        )
        candidates.append(candidate)
        dirs[:] = []

    candidates.sort(key=lambda item: item.rel_skill_path)
    return candidates


def _matches_subpath(candidate: DiscoveredSkill, subpath: str) -> bool:
    norm = subpath.strip("/")
    if not norm:
        return True
    if candidate.rel_dir == norm or candidate.rel_dir.endswith("/" + norm):
        return True
    if candidate.meta is not None and candidate.meta.name == norm:
        return True
    return candidate.meta is not None and candidate.meta.name == norm.split("/")[-1]


def discover_for_source(
    source: Source, tree: SourceTree
) -> list[DiscoveredSkill]:
    """根据来源里的子路径 / skill 提示筛选候选 skills。"""
    root = tree.root
    base = root
    restricted = False
    if source.subpath:
        candidate_path = root / source.subpath
        if candidate_path.is_dir():
            base = candidate_path
            restricted = True
        elif candidate_path.is_file():
            if candidate_path.name.lower() != "skill.md":
                raise LunaError(
                    f"来源路径 {source.subpath} 不是 skills 目录或 SKILL.md。"
                )
            base = candidate_path.parent
            restricted = True

    candidates = scan_skills(base, repo_root=root)
    if source.subpath and not restricted:
        filtered = [
            item for item in candidates if _matches_subpath(item, source.subpath)
        ]
        if filtered:
            candidates = filtered

    if source.skill_hint:
        filtered = [
            item
            for item in candidates
            if item.meta is not None and item.meta.name == source.skill_hint
        ]
        if filtered:
            candidates = filtered

    return candidates
