import tempfile
import threading
import time
from pathlib import Path

import psutil

from converter import messages
from converter.messages import ConvertError

import subprocess

POLL_S = 0.2


class Cancelled(Exception):
    """The job was cancelled while a child process was running."""


def _tree(proc: psutil.Process) -> list[psutil.Process]:
    try:
        return [proc, *proc.children(recursive=True)]
    except psutil.Error:
        return [proc]


def _tree_rss(proc: psutil.Process) -> int:
    total = 0
    for p in _tree(proc):
        try:
            total += p.memory_info().rss
        except psutil.Error:
            pass
    return total


def _kill_tree(proc: psutil.Process) -> None:
    procs = _tree(proc)
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=5)


def run_limited(
    cmd: list[str],
    *,
    cwd: Path,
    timeout_s: float,
    memory_limit: int,
    cancel: threading.Event,
) -> None:
    """Run cmd; kill its whole process tree on timeout, memory excess, cancel or error."""
    with tempfile.TemporaryFile() as out:
        child = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=out, stdin=subprocess.DEVNULL)
        try:
            ps = psutil.Process(child.pid)
            deadline = time.monotonic() + timeout_s
            while True:
                try:
                    code = child.wait(timeout=POLL_S)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if cancel.is_set():
                    _kill_tree(ps)
                    raise Cancelled()
                if _tree_rss(ps) > memory_limit:
                    _kill_tree(ps)
                    raise ConvertError(messages.TOO_BIG_MEMORY, 422)
                if time.monotonic() >= deadline:
                    _kill_tree(ps)
                    raise ConvertError(messages.TIMEOUT, 422)
        finally:
            if child.poll() is None:
                try:
                    _kill_tree(psutil.Process(child.pid))
                except psutil.Error:
                    child.kill()
            child.wait()
    if code != 0:
        raise ConvertError(messages.UNREADABLE, 422)
