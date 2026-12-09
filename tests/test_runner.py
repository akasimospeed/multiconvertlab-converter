import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

from converter import messages
from converter.runner import Cancelled, run_limited

PY = sys.executable


def run(code, tmp_path, timeout_s=20, memory_limit=430_000_000, cancel=None):
    run_limited(
        [PY, '-c', code],
        cwd=tmp_path,
        timeout_s=timeout_s,
        memory_limit=memory_limit,
        cancel=cancel or threading.Event(),
    )


SPAWN_SLEEPER = (
    'import subprocess, sys, os, time\n'
    'g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])\n'
    'open("pids.txt", "w").write(f"{os.getpid()} {g.pid}")\n'
)


def assert_pids_gone(tmp_path):
    pids = [int(p) for p in (tmp_path / 'pids.txt').read_text().split()]
    time.sleep(0.3)
    assert not any(psutil.pid_exists(p) and psutil.Process(p).status() != psutil.STATUS_ZOMBIE for p in pids)


def test_ok_returns(tmp_path):
    run('print("hi")', tmp_path)


def test_nonzero_exit_unreadable(tmp_path):
    with pytest.raises(messages.ConvertError) as e:
        run('import sys; sys.exit(3)', tmp_path)
    assert e.value.message == messages.UNREADABLE
    assert e.value.status == 422


def test_timeout_kills_tree(tmp_path):
    pidfile = tmp_path / 'pids.txt'
    code = (
        'import subprocess, sys, time, os\n'
        f'g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])\n'
        f'open(r"{pidfile}", "w").write(f"{{os.getpid()}} {{g.pid}}")\n'
        'time.sleep(30)\n'
    )
    start = time.monotonic()
    with pytest.raises(messages.ConvertError) as e:
        run(code, tmp_path, timeout_s=1)
    assert time.monotonic() - start < 3.5
    assert e.value.message == messages.TIMEOUT
    assert e.value.status == 422
    pids = [int(p) for p in pidfile.read_text().split()]
    time.sleep(0.3)
    assert not any(psutil.pid_exists(p) and psutil.Process(p).status() != psutil.STATUS_ZOMBIE for p in pids)


ALLOC = (
    'import time\n'
    'held = []\n'
    'for _ in range(20):\n'
    '    held.append(bytearray(b"x" * 10_000_000))\n'
    '    time.sleep(0.05)\n'
    'time.sleep(10)\n'
)


def test_memory_limit_kills(tmp_path):
    with pytest.raises(messages.ConvertError) as e:
        run(SPAWN_SLEEPER + ALLOC, tmp_path, memory_limit=80_000_000)
    assert e.value.message == messages.TOO_BIG_MEMORY
    assert e.value.status == 422
    assert_pids_gone(tmp_path)


def test_cancel_kills(tmp_path):
    cancel = threading.Event()
    threading.Timer(1.0, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(Cancelled):
        run(SPAWN_SLEEPER + 'time.sleep(30)', tmp_path, cancel=cancel)
    assert_pids_gone(tmp_path)
    assert time.monotonic() - start < 3


def test_grandchild_memory_counts(tmp_path):
    code = (
        'import subprocess, sys, time\n'
        'g = subprocess.Popen([sys.executable, "-c", ' + repr(ALLOC) + '])\n'
        'g.wait()\n'
    )
    with pytest.raises(messages.ConvertError) as e:
        run(code, tmp_path, memory_limit=80_000_000)
    assert e.value.message == messages.TOO_BIG_MEMORY


def test_orphan_grandchild_killed_on_normal_exit(tmp_path):
    code = (
        'import subprocess, sys\n'
        'g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])\n'
        'open("pids.txt", "w").write(str(g.pid))\n'
    )
    run(code, tmp_path)
    assert_pids_gone(tmp_path)
