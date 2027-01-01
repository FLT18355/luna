"""子进程命令的构造与执行。"""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass

from luna.errors import CommandTimeout, LunaError

C_LOCALE_ENV = {
    **os.environ,
    "LC_ALL": "C",
    "LANG": "C",
    "LANGUAGE": "C",
}

# 查询类命令的默认超时时间（秒）；避免网络受限时卡住整个命令或后台刷新
DEFAULT_OUTDATED_TIMEOUT = 15.0
OUTDATED_TIMEOUT = DEFAULT_OUTDATED_TIMEOUT
DEFAULT_SEARCH_TIMEOUT = 15.0


def _config_timeout(attr: str, default: float) -> float | None:
    try:
        from luna.config import load_config

        value = getattr(load_config(), attr)
    except LunaError:
        return default
    if value <= 0:
        return None
    return float(value)


def outdated_timeout() -> float | None:
    """从配置读取更新检查超时（秒）；0 表示不限制。"""
    return _config_timeout("outdated_timeout", DEFAULT_OUTDATED_TIMEOUT)


def search_timeout() -> float | None:
    """从配置读取搜索超时（秒）；0 表示不限制。"""
    return _config_timeout("search_timeout", DEFAULT_SEARCH_TIMEOUT)

_active_lock = threading.Lock()
_active_processes: set[subprocess.Popen[str]] = set()
_captures_stopped = False


def is_root() -> bool:
    geteuid = getattr(os, "geteuid", None)
    return bool(geteuid and geteuid() == 0)


def privilege_tool() -> str | None:
    """查找可用的提权工具，返回命令名。"""
    for tool in ("sudo", "doas"):
        if shutil.which(tool):
            return tool
    return None


@dataclass
class Command:
    """一条待执行的命令。"""

    argv: list[str]
    sudo: bool = False

    def display_argv(self) -> list[str]:
        argv = list(self.argv)
        if self.sudo and not is_root():
            tool = privilege_tool()
            if tool:
                argv.insert(0, tool)
        return argv

    def render(self) -> str:
        return shlex.join(self.display_argv())

    def resolved_argv(self) -> list[str]:
        argv = list(self.argv)
        if self.sudo and not is_root():
            tool = privilege_tool()
            if tool is None:
                raise LunaError("该操作需要 root 权限，但没有找到 sudo 或 doas。")
            argv.insert(0, tool)
        return argv


def print_command(command: Command) -> None:
    from luna.theme import console

    console.print(f"[luna.muted]→[/] [luna.cmd]{command.render()}[/]")


def can_prompt() -> bool:
    """当前是否处于可交互终端。"""
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (OSError, ValueError):
        return False


def ask_confirm(prompt: str, *, default: bool = True) -> bool:
    """在交互式终端里询问确认；直接回车取 default（默认确认）。"""
    from luna.theme import console

    hint = r"[luna.ok]\[Y/n][/]" if default else r"[luna.muted]\[y/N][/]"
    try:
        answer = console.input(f"[luna.warn]{prompt}[/] {hint} ")
    except (EOFError, OSError, KeyboardInterrupt):
        console.print()
        return False
    text = answer.strip().lower()
    if not text:
        return default
    return text in {"y", "yes"}


def execute(
    commands: list[Command],
    *,
    dry_run: bool = False,
    ask: bool = False,
    continue_on_error: bool = False,
    report: bool = True,
    record: bool = True,
) -> None:
    """依次执行命令；dry_run 只打印，ask 在交互终端里先确认。

    continue_on_error 为 True 时，单条命令失败会提示并继续执行其余命令，
    最后再抛出汇总错误；默认仍然是遇到失败立即停止。
    report 为 False 时不打印最后的「已执行 N 条命令」，record 为 False 时不写入
    操作历史，两者都用于 info 这类只读查询。
    """
    if not commands:
        return
    for command in commands:
        print_command(command)

    if dry_run:
        from luna.theme import console

        console.print("[luna.warn]dry-run 模式，以上命令没有实际执行。[/]")
        return

    if ask and can_prompt():
        count = f"{len(commands)} 条命令"
        if not ask_confirm(f"即将执行以上 {count}，确认继续？"):
            from luna.theme import warn

            warn("已取消，没有执行任何命令。")
            return

    failures: list[str] = []
    for command in commands:
        try:
            argv = command.resolved_argv()
            try:
                completed = subprocess.run(argv, check=False)
            except FileNotFoundError as exc:
                raise LunaError(f"找不到可执行文件：{argv[0]}") from exc
            except PermissionError as exc:
                raise LunaError(f"没有权限执行：{shlex.join(argv)}") from exc
            except OSError as exc:
                raise LunaError(f"无法执行命令 {shlex.join(argv)}：{exc}") from exc
            if completed.returncode != 0:
                raise LunaError(f"命令执行失败（退出码 {completed.returncode}）：{shlex.join(argv)}")
        except LunaError as exc:
            if not continue_on_error:
                raise
            failures.append(str(exc))
            from luna.theme import error

            error(f"已跳过：{exc}")
            continue
        if record:
            from luna.history import record_command

            record_command(argv)

    if failures:
        raise LunaError(f"有 {len(failures)} 条命令执行失败，其余命令已继续执行。")

    if report:
        from luna.theme import success

        success(f"已执行 {len(commands)} 条命令。")


def _kill_process_group(proc: subprocess.Popen[str]) -> None:
    """结束查询子进程及其开启的子进程，防止留下孤儿进程。"""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def terminate_active_captures() -> None:
    """停止所有正在运行的查询子进程（守护进程退出时调用）。"""
    global _captures_stopped
    _captures_stopped = True
    with _active_lock:
        processes = list(_active_processes)
    for proc in processes:
        _kill_process_group(proc)


def capture(
    argv: list[str],
    *,
    c_locale: bool = True,
    timeout: float | None = None,
    raise_on_timeout: bool = False,
) -> subprocess.CompletedProcess[str]:
    """运行命令并捕获输出，不因为返回码非 0 而抛错。

    timeout 为 None 时不限制时间；超时后会结束整个子进程组。
    raise_on_timeout 为 True 时超时抛出 CommandTimeout，否则返回码为 124。
    """
    env = C_LOCALE_ENV if c_locale else None
    if _captures_stopped:
        if raise_on_timeout:
            raise CommandTimeout("刷新已停止")
        return subprocess.CompletedProcess(argv, returncode=130, stdout="", stderr="已停止")
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            start_new_session=True,
        )
    except OSError as exc:
        return subprocess.CompletedProcess(argv, returncode=127, stdout="", stderr=str(exc))

    with _active_lock:
        _active_processes.add(proc)
    try:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_process_group(proc)
            try:
                stdout, stderr = proc.communicate(timeout=1.0)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
            if raise_on_timeout:
                raise CommandTimeout(f"命令执行超时（{timeout:g} 秒）：{shlex.join(argv)}")
            return subprocess.CompletedProcess(
                argv,
                returncode=124,
                stdout=stdout or "",
                stderr=stderr or f"命令执行超时（{timeout:g} 秒）",
            )
        if _captures_stopped and raise_on_timeout:
            raise CommandTimeout("刷新已停止")
        return subprocess.CompletedProcess(
            argv,
            returncode=proc.returncode,
            stdout=stdout,
            stderr=stderr,
        )
    finally:
        with _active_lock:
            _active_processes.discard(proc)
