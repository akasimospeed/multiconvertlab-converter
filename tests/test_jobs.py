from pathlib import Path

from converter import messages
from converter.jobs import JobStore, constant_name
from converter.settings import Settings


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_store(tmp_path, **kw):
    clock = Clock()
    settings = Settings(allowed_origins=('x',), **kw)
    return JobStore(settings, tmp_path / 'jobs', clock), clock


def test_constant_name_maps_messages():
    assert constant_name(messages.TOO_BIG_MEMORY) == 'TOO_BIG_MEMORY'
    assert constant_name('something else') == 'UNKNOWN'


def test_new_dir_and_queue_position(tmp_path):
    store, _ = make_store(tmp_path)
    store.reset_root()
    a = store.new_job('to-pdf')
    assert a.dir.is_dir() and a.dir.parent == tmp_path / 'jobs'
    a.kind, a.size = 'docx', 10
    store.enqueue(a)
    b = store.new_job('to-pdf')
    b.kind, b.size = 'docx', 10
    assert store.enqueue(b) == 1
    assert store.position(b) == 1


def test_queue_full_refused_with_busy(tmp_path):
    import pytest

    from converter.messages import ConvertError

    store, _ = make_store(tmp_path, max_waiting=1)
    store.reset_root()
    for i in range(2):
        j = store.new_job('to-pdf')
        j.kind, j.size = 'docx', 1
        if i == 0:
            store.enqueue(j)
        else:
            with pytest.raises(ConvertError) as e:
                store.enqueue(j)
            assert e.value.status == 503 and e.value.message == messages.BUSY


def test_sweep_removes_old_and_orphans(tmp_path):
    store, clock = make_store(tmp_path)
    store.reset_root()
    j = store.new_job('to-pdf')
    j.state, j.finished_at = 'failed', clock()
    store.jobs[j.id] = j
    (tmp_path / 'jobs' / 'stray').mkdir()
    clock.t += 599
    store.sweep()
    assert j.id in store.jobs and not (tmp_path / 'jobs' / 'stray').exists()
    clock.t += 2
    store.sweep()
    assert j.id not in store.jobs and not j.dir.exists()
