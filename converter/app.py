import asyncio
import logging
import math
import shutil
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from python_multipart.multipart import MultipartParser, parse_options_header
from starlette.background import BackgroundTask

from converter import messages
from converter.engines import Engine, RealEngine
from converter.jobs import Job, JobStore
from converter.messages import ConvertError
from converter.pdfcheck import check_pdf
from converter.ratelimit import RateLimiter
from converter.runner import Cancelled, run_limited
from converter.settings import Settings, load_settings
from converter.sniff import detect_kind

log = logging.getLogger('converter.app')

SWEEP_EVERY_S = 30
REFUSAL_LOG_EVERY_S = 3600
OVERHEAD_BYTES = 1_000_000  # multipart boundaries and the small `tool` field
FIELD_MAX_BYTES = 100
MAX_UPLOADS = 3

RESULTS = {
    'to-pdf': ('result.pdf', 'application/pdf'),
    'to-word': ('result.docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
}


def _bad_request() -> ConvertError:
    return ConvertError(messages.UNREADABLE, 400)


def client_ip(request: Request) -> str:
    ip = request.headers.get('true-client-ip')
    if ip:
        return ip.strip()
    forwarded = request.headers.get('x-forwarded-for')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.client.host if request.client else 'unknown'


async def read_upload(request: Request, job: Job, max_bytes: int, timeout_s: float) -> tuple[str | None, str | None]:
    """Stream the multipart body to job.dir/upload. Returns (filename, tool)."""
    ctype, opts = parse_options_header(request.headers.get('content-type', ''))
    boundary = opts.get(b'boundary')
    if ctype != b'multipart/form-data' or not boundary:
        raise _bad_request()

    upload = job.dir / 'upload'
    st: dict = {'name': None, 'filename': None, 'field': bytearray(), 'value': bytearray(), 'headers': {}}
    out: dict = {'file': None, 'filename': None, 'tool': bytearray(), 'have_file': False, 'size': 0, 'current': None}

    def part_begin():
        st['headers'] = {}
        out['current'] = None

    def header_field(data, start, end):
        st['field'] += data[start:end]

    def header_value(data, start, end):
        st['value'] += data[start:end]

    def header_end():
        st['headers'][bytes(st['field']).lower()] = bytes(st['value'])
        st['field'], st['value'] = bytearray(), bytearray()

    def headers_finished():
        disposition = st['headers'].get(b'content-disposition', b'')
        _, params = parse_options_header(disposition)
        name = params.get(b'name', b'')
        if name == b'file' and not out['have_file']:
            out['have_file'] = True
            out['current'] = 'file'
            out['filename'] = params.get(b'filename', b'').decode('utf-8', 'ignore')
            out['file'] = open(upload, 'wb')
        elif name == b'tool':
            out['current'] = 'tool'
            out['tool'] = bytearray()

    def part_data(data, start, end):
        chunk = data[start:end]
        if out['current'] == 'file':
            out['size'] += len(chunk)
            if out['size'] > max_bytes:
                raise ConvertError(messages.TOO_BIG_UPLOAD, 413)
            out['file'].write(chunk)
        elif out['current'] == 'tool':
            out['tool'] += chunk
            if len(out['tool']) > FIELD_MAX_BYTES:
                raise _bad_request()

    def part_end():
        if out['file'] is not None:
            out['file'].close()
            out['file'] = None

    parser = MultipartParser(
        boundary,
        callbacks={
            'on_part_begin': part_begin,
            'on_header_field': header_field,
            'on_header_value': header_value,
            'on_header_end': header_end,
            'on_headers_finished': headers_finished,
            'on_part_data': part_data,
            'on_part_end': part_end,
        },
    )
    total = 0
    try:
        async with asyncio.timeout(timeout_s):
            async for chunk in request.stream():
                total += len(chunk)
                if total > max_bytes + OVERHEAD_BYTES:
                    raise ConvertError(messages.TOO_BIG_UPLOAD, 413)
                parser.write(chunk)
        parser.finalize()
    except ConvertError:
        raise
    except TimeoutError:
        raise ConvertError(messages.UPLOAD_SLOW, 408)
    except Exception as e:
        if isinstance(e, asyncio.CancelledError):
            raise
        raise _bad_request()
    finally:
        if out['file'] is not None:
            out['file'].close()
    if not out['have_file']:
        raise _bad_request()
    tool = bytes(out['tool']).decode('utf-8', 'ignore') if out['tool'] else None
    return out['filename'], tool


def create_app(
    settings: Settings | None = None,
    engine: Engine | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    settings = settings or load_settings()
    engine = engine or RealEngine()
    root = Path(tempfile.gettempdir()) / 'mcl-jobs'
    store = JobStore(settings, root, clock)
    limiter = RateLimiter(settings.rate_per_hour, 3600, clock)
    refused = {'origin': 0, 'rate': 0}
    wake = asyncio.Event()

    if not logging.getLogger('converter').handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
        logging.getLogger('converter').addHandler(handler)
        logging.getLogger('converter').setLevel(logging.INFO)

    def convert(job: Job) -> Path:
        """Runs in a thread."""
        assert job.src is not None and job.kind is not None
        work = job.dir / 'work'
        work.mkdir()

        def run(cmd: list[str], cwd: Path) -> None:
            run_limited(
                cmd,
                cwd=cwd,
                timeout_s=settings.timeout_s,
                memory_limit=settings.memory_limit,
                cancel=job.cancel,
            )

        if job.tool == 'to-pdf':
            produced = engine.to_pdf(job.src, job.kind, work, run)
        else:
            produced = engine.to_word(job.src, work, run)
        final = job.dir / RESULTS[job.tool][0]
        shutil.move(str(produced), str(final))
        job.src.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)
        return final

    async def worker() -> None:
        while True:
            while not store.waiting:
                wake.clear()
                await wake.wait()
            job = store.waiting.pop(0)
            store.running = job
            job.state = 'working'
            started = time.monotonic()
            result: Path | None = None
            message: str | None = None
            cancelled = False
            try:
                result = await asyncio.to_thread(convert, job)
            except Cancelled:
                cancelled = True
            except ConvertError as e:
                message = e.message
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning('job error type=%s', type(e).__name__)
                message = messages.UNREADABLE
            finally:
                store.running = None
                job.ended.set()
            if cancelled or job.id not in store.jobs:
                store.remove(job)
                shutil.rmtree(job.dir, ignore_errors=True)
                continue
            if result is None:
                shutil.rmtree(job.dir / 'work', ignore_errors=True)
                if job.src:
                    job.src.unlink(missing_ok=True)
            store.finish(job, result=result, message=message, seconds=time.monotonic() - started)

    async def sweeper() -> None:
        while True:
            await asyncio.sleep(SWEEP_EVERY_S)
            store.sweep()
            limiter.prune()

    async def refusal_log() -> None:
        while True:
            await asyncio.sleep(REFUSAL_LOG_EVERY_S)
            log.info('refused origin=%d rate=%d', refused['origin'], refused['rate'])
            refused['origin'] = refused['rate'] = 0

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        store.reset_root()
        tasks = [asyncio.create_task(c()) for c in (worker, sweeper, refusal_log)]
        try:
            yield
        finally:
            if store.running:
                store.running.cancel.set()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_methods=['GET', 'POST', 'DELETE'],
        allow_headers=['*'],
    )

    @app.exception_handler(ConvertError)
    async def convert_error(_: Request, e: ConvertError):
        return JSONResponse({'message': e.message}, status_code=e.status)

    @app.get('/health')
    async def health():
        return {'ok': True}

    @app.post('/jobs', status_code=202)
    async def create_job(request: Request):
        origin = request.headers.get('origin')
        if origin is None or origin not in settings.allowed_origins:
            refused['origin'] += 1
            raise ConvertError(messages.ORIGIN, 403)
        ip = client_ip(request)
        if not limiter.check(ip):
            refused['rate'] += 1
            raise ConvertError(messages.RATE, 429)
        try:
            length = int(request.headers.get('content-length', '0'))
        except ValueError:
            length = 0
        if length > settings.max_bytes + OVERHEAD_BYTES:
            raise ConvertError(messages.TOO_BIG_UPLOAD, 413)

        if len(store.uploading) >= MAX_UPLOADS:
            raise ConvertError(messages.BUSY, 503)
        job = store.new_job()
        try:
            filename, tool = await read_upload(request, job, settings.max_bytes, settings.upload_timeout_s)
            if tool not in RESULTS:
                raise _bad_request()
            job.tool = tool  # type: ignore[assignment]
            upload = job.dir / 'upload'
            job.size = upload.stat().st_size
            kind = detect_kind(upload, filename or '')
            if tool == 'to-pdf' and kind == 'pdf':
                raise ConvertError(messages.WRONG_TYPE_PDF, 415)
            if tool == 'to-word' and kind != 'pdf':
                raise ConvertError(messages.WRONG_TYPE_WORD, 415)
            job.kind = kind
            job.src = job.dir / f'input.{kind}'
            upload.rename(job.src)
            if tool == 'to-word':
                job.pages = await asyncio.to_thread(check_pdf, job.src, settings.max_pdf_pages)
                estimate = 4 * job.pages + 5
            else:
                estimate = 6 + 3 * math.ceil(job.size / 1_000_000)
            position = store.enqueue(job)
        except ConvertError:
            store.discard(job)
            raise
        except Exception as e:
            store.discard(job)
            log.warning('upload error type=%s', type(e).__name__)
            raise ConvertError(messages.UNREADABLE, 415)
        except BaseException:
            store.discard(job)
            raise
        limiter.record(ip)
        wake.set()
        return JSONResponse({'id': job.id, 'position': position, 'estimate_s': estimate}, status_code=202)

    @app.get('/jobs/{job_id}')
    async def job_status(job_id: str):
        job = store.jobs.get(job_id)
        if job is None:
            raise ConvertError(messages.GONE, 404)
        if job.state == 'queued':
            return {'state': 'queued', 'position': store.position(job)}
        if job.state == 'failed':
            return {'state': 'failed', 'message': job.message}
        return {'state': job.state}

    @app.get('/jobs/{job_id}/file')
    async def job_file(job_id: str, request: Request):
        job = store.jobs.get(job_id)
        if job is None:
            raise ConvertError(messages.GONE, 404)
        if job.state != 'done' or job.result is None:
            raise ConvertError(messages.GONE, 409)
        name, media_type = RESULTS[job.tool]

        store.remove(job)
        # Count from the end of the conversion, so a stuck download is still gone within keep_s + one sweep.
        store.downloading[job.id] = job.finished_at if job.finished_at is not None else clock()
        # No Range support: a refused Range would skip the cleanup below.
        request.scope['headers'] = [(k, v) for k, v in request.scope['headers'] if k.lower() != b'range']

        async def cleanup() -> None:
            shutil.rmtree(job.dir, ignore_errors=True)
            store.downloading.pop(job.id, None)

        return FileResponse(job.result, media_type=media_type, filename=name, background=BackgroundTask(cleanup))

    @app.delete('/jobs/{job_id}', status_code=204)
    async def job_cancel(job_id: str):
        job = store.jobs.get(job_id)
        if job is not None:
            job.cancel.set()
            store.remove(job)
            if store.running is job:
                try:
                    await asyncio.wait_for(job.ended.wait(), 10)
                except asyncio.TimeoutError:
                    pass
            shutil.rmtree(job.dir, ignore_errors=True)
        return Response(status_code=204)

    return app


app = create_app()
