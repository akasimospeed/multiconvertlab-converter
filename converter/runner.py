import os
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import psutil

from converter import messages
from converter.messages import ConvertError

POLL_S = 0.2


class Cancelled(Exception):
    """The job was cancelled while a child process was running."""


def _descendants(proc: psutil.Process) -> list[psutil.Process]:
    try:
        return proc.children(recursive=True)
    except psutil.Error:
        pass
    # Listing the whole subtree failed: walk it one process at a time.
    found: list[psutil.Process] = []
    todo = [proc]
    while todo:
        p = todo.pop()
        try:
            kids = p.children()
        except psutil.Error:
            continue
        found.extend(kids)
        todo.extend(kids)
    return found


def _kill_all(procs: list[psutil.Process]) -> None:
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=1)


def _rss(procs) -> int:
    total = 0
    for p in procs:
        try:
            total += p.memory_info().rss
        except psutil.Error:
            pass
    return total


def run_limited(
    cmd: list[str],
    *,
    cwd: Path,
    timeout_s: float,
    memory_limit: int,
    cancel: threading.Event,
    env: dict[str, str] | None = None,
) -> None:
    """Run cmd; kill its whole process tree on every exit path."""
    posix = os.name == 'posix'
    with tempfile.TemporaryFile() as out:
        child = subprocess.Popen(
            cmd, cwd=cwd, env=env, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
            start_new_session=posix,
        )
        seen: dict[int, psutil.Process] = {}
        ps = None
        try:
            ps = psutil.Process(child.pid)
            seen[child.pid] = ps
            deadline = time.monotonic() + timeout_s
            while True:
                try:
                    code = child.wait(timeout=POLL_S)
                    break
                except subprocess.TimeoutExpired:
                    pass
                for d in _descendants(ps):
                    seen.setdefault(d.pid, d)
                alive = [p for p in seen.values() if p.is_running()]
                if cancel.is_set():
                    raise Cancelled()
                if _rss(alive) > memory_limit:
                    raise ConvertError(messages.TOO_BIG_MEMORY, 422)
                if time.monotonic() >= deadline:
                    raise ConvertError(messages.TIMEOUT, 422)
        finally:
            if ps is not None:
                for d in _descendants(ps):
                    seen.setdefault(d.pid, d)
            _kill_all([p for p in seen.values() if p.is_running()])
            if posix:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            child.wait()
    if code != 0:
        raise ConvertError(messages.UNREADABLE, 422)
