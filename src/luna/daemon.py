"""可选的轻量后台缓存刷新守护进程。"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from luna.errors import LunaError
from luna.paths import state_dir

DEFAULT_INTERVAL = 1800
MIN_INTERVAL = 30


def state_file():
    return state_dir() / "daemon.json"


def log_file():
    return state_dir() / "daemon.log"


@dataclass
class DaemonStatus:
    running: bool
    pid: int | None = None
    meta: dict[str, object] | None = None


def _read_meta() -> dict[str, object] | None:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _write_meta(meta: dict[str, object]) -> None:
    path = state_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".daemon.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    # 在部分容器 / proot 环境中，已退出的子进程可能变成僵尸进程而没有及时回收
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        state = stat.rsplit(")", 1)[1].split()[0]
        if state == "Z":
            return False
    except (OSError, IndexError):
        pass
    return True


def _log(message: str) -> None:
    try:
        path = log_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


def status() -> DaemonStatus:
    meta = _read_meta()
    pid: int | None = None
    if meta is not None and isinstance(meta.get("pid"), int):
        pid = meta["pid"]
    running = pid is not None and _pid_alive(pid)
    return DaemonStatus(running=running, pid=pid if running else None, meta=meta)


def _tail_log(limit: int = 300) -> str:
    try:
        text = log_file().read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text[-limit:]


def start(interval: int = DEFAULT_INTERVAL) -> tuple[bool, int]:
    """启动守护进程；已在运行时返回现有 PID。"""
    if interval < MIN_INTERVAL:
        raise LunaError(f"刷新间隔不能小于 {MIN_INTERVAL} 秒。")
    current = status()
    if current.running and current.pid is not None:
        return False, current.pid
    if os.name != "posix":
        raise LunaError("当前系统不支持后台守护进程。")

    directory = state_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        log_handle = log_file().open("a", encoding="utf-8")
    except OSError as exc:
        raise LunaError(f"无法启动守护进程：{exc}") from exc

    try:
        process = subprocess.Popen(
            [sys.executable, "-m", "luna", "daemon", "run", "--interval", str(interval)],
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    except OSError as exc:
        raise LunaError(f"无法启动守护进程：{exc}") from exc
    finally:
        log_handle.close()

    now = time.time()
    initial = {
        "pid": process.pid,
        "started": int(now),
        "interval": interval,
        "last_refresh": None,
    }
    # 等待子进程写入自己的状态；若子进程启动失败则给出日志提示
    deadline = time.time() + 2.0
    meta: dict[str, object] | None = None
    while time.time() < deadline:
        meta = _read_meta()
        if meta is not None and meta.get("pid") == process.pid:
            break
        if process.poll() is not None:
            tail = _tail_log()
            detail = f"：{tail}" if tail else ""
            raise LunaError(f"守护进程启动失败（退出码 {process.returncode}）{detail}")
        time.sleep(0.03)
    else:
        # 子进程仍在启动中，先记录初始状态
        _write_meta(initial)
    return True, process.pid


def stop() -> tuple[bool, int | None]:
    """停止守护进程，返回 (是否发送了停止信号, PID)。"""
    current = status()
    meta = _read_meta()
    if not current.running or current.pid is None:
        if meta is not None:
            try:
                state_file().unlink()
            except OSError:
                pass
        return False, current.pid

    pid = current.pid
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except OSError as exc:
        raise LunaError(f"无法停止守护进程（PID {pid}）：{exc}") from exc

    deadline = time.time() + 2.0
    while time.time() < deadline and _pid_alive(pid):
        time.sleep(0.05)
    if _pid_alive(pid):
        # 子进程可能正在执行耗时的刷新，超时后强制结束自己的守护进程
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        time.sleep(0.1)

    latest = _read_meta()
    if latest is not None and latest.get("pid") == pid:
        try:
            state_file().unlink()
        except OSError:
            pass
    return True, pid


def refresh_now() -> dict[str, object]:
    """立即在前台执行一次缓存刷新。"""
    from luna.refresh import refresh_all

    summary = refresh_all()
    skipped = summary.get("outdated_skipped")
    skipped_note = (
        f"，跳过 {'、'.join(str(name) for name in skipped)}"
        if isinstance(skipped, list) and skipped
        else ""
    )
    _log(
        "手动刷新完成："
        f"可用 {summary.get('available', 0)} 个，"
        f"版本 {summary.get('versions', 0)} 个，"
        f"可升级 {summary.get('outdated_packages', 0)} 个{skipped_note}"
    )
    return summary


def run_daemon(interval: int = DEFAULT_INTERVAL) -> int:
    """守护进程主循环（由 luna daemon start 在后台启动）。"""
    from luna.refresh import refresh_all

    if interval < MIN_INTERVAL:
        interval = MIN_INTERVAL

    stop_event = threading.Event()

    def _handle_signal(signum: int, frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    meta: dict[str, object] = {
        "pid": os.getpid(),
        "started": int(time.time()),
        "interval": interval,
        "last_refresh": None,
        "last_error": None,
    }
    _write_meta(meta)
    _log(f"守护进程启动（PID {os.getpid()}，间隔 {interval} 秒）")

    while not stop_event.is_set():
        result: dict[str, object] = {}
        done = threading.Event()

        def _worker() -> None:
            try:
                result["summary"] = refresh_all()
            except Exception as exc:  # 守护进程不能因为单次失败退出
                result["error"] = str(exc)
            finally:
                done.set()

        # 刷新放在后台线程，收到停止信号时可以立刻退出
        worker = threading.Thread(target=_worker, name="luna-refresh", daemon=True)
        worker.start()
        while not stop_event.is_set() and not done.is_set():
            done.wait(0.2)
        if stop_event.is_set():
            break

        meta["last_refresh"] = int(time.time())
        if "error" in result:
            meta["last_error"] = result["error"]
            _log(f"刷新失败：{result['error']}")
        else:
            summary = result.get("summary")
            meta["last_error"] = None
            if isinstance(summary, dict):
                meta["last_summary"] = summary
                _log(
                    "刷新完成："
                    f"可用 {summary.get('available', 0)} 个，"
                    f"版本 {summary.get('versions', 0)} 个，"
                    f"可升级 {summary.get('outdated_packages', 0)} 个"
                )
        _write_meta(meta)
        stop_event.wait(interval)

    # 停止时结束仍在进行的查询子进程，避免留下孤儿进程
    from luna.runner import terminate_active_captures

    terminate_active_captures()
    current = _read_meta()
    if current is not None and current.get("pid") == os.getpid():
        try:
            state_file().unlink()
        except OSError:
            pass
    _log("守护进程已停止")
    return 0
