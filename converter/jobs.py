import asyncio
import logging
import secrets
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

from converter import messages
from converter.messages import ConvertError
from converter.settings import Settings
from converter.sniff import Kind

log = logging.getLogger('converter.jobs')

State = Literal['queued', 'working', 'done', 'failed']
Tool = Literal['to-pdf', 'to-word']

_NAMES = {
    getattr(messages, n): n
    for n in dir(messages)
    if n.isupper() and isinstance(getattr(messages, n), str)
}


def constant_name(message: str) -> str:
    return _NAMES.get(message, 'UNKNOWN')


@dataclass
class Job:
    id: str
    tool: Tool
    dir: Path
    kind: Kind | None = None
    size: int = 0
    pages: int = 0
    state: State = 'queued'
    message: str | None = None
    result: Path | None = None
    finished_at: float | None = None
    started_at: float | None = None
    src: Path | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    ended: asyncio.Event = field(default_factory=asyncio.Event)


class JobStore:
    """All jobs of this process. Touched only from the event loop (and the sweep in tests)."""

    def __init__(self, settings: Settings, root: Path, clock: Callable[[], float]):
        self.settings = settings
        self.root = root
        self.clock = clock
        self.jobs: dict[str, Job] = {}
        self.waiting: list[Job] = []
        self.running: Job | None = None
        self.uploading: set[str] = set()
        self.downloading: dict[str, float] = {}  # job id -> when the download started

    def reset_root(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir(parents=True, exist_ok=True)

    def new_job(self, tool: Tool = 'to-pdf') -> Job:
        job_id = secrets.token_urlsafe(16)
        folder = self.root / job_id
        folder.mkdir(parents=True)
        self.uploading.add(job_id)
        return Job(id=job_id, tool=tool, dir=folder)

    def discard(self, job: Job) -> None:
        """Forget a job that never got accepted, and delete its folder."""
        self.uploading.discard(job.id)
        shutil.rmtree(job.dir, ignore_errors=True)

    def enqueue(self, job: Job) -> int:
        if len(self.waiting) >= self.settings.max_waiting:
            raise ConvertError(messages.BUSY, 503)
        self.uploading.discard(job.id)
        position = len(self.waiting) + (1 if self.running else 0)
        self.waiting.append(job)
        self.jobs[job.id] = job
        return position

    def position(self, job: Job) -> int:
        return self.waiting.index(job) + (1 if self.running else 0)

    def remove(self, job: Job) -> None:
        self.jobs.pop(job.id, None)
        if job in self.waiting:
            self.waiting.remove(job)

    def finish(self, job: Job, *, result: Path | None, message: str | None, seconds: float) -> None:
        job.finished_at = self.clock()
        if result is not None:
            job.state, job.result = 'done', result
            outcome = 'done'
        else:
            job.state, job.message = 'failed', message
            outcome = f'failed:{constant_name(message or "")}'
        log.info('tool=%s kind=%s bytes=%d seconds=%.1f result=%s', job.tool, job.kind, job.size, seconds, outcome)

    def sweep(self) -> None:
        now = self.clock()
        for job in list(self.jobs.values()):
            if job.finished_at is not None and now - job.finished_at > self.settings.keep_s:
                self.remove(job)
                shutil.rmtree(job.dir, ignore_errors=True)
        for job_id, since in list(self.downloading.items()):
            if now - since > self.settings.keep_s:
                del self.downloading[job_id]
                shutil.rmtree(self.root / job_id, ignore_errors=True)
        known = set(self.jobs) | self.uploading | set(self.downloading)
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return
        for entry in entries:
            if entry.name not in known:
                shutil.rmtree(entry, ignore_errors=True)
