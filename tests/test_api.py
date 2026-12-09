import logging
import sys
import tempfile
import threading
import time

import pytest
from fastapi.testclient import TestClient

from converter import messages
from converter.app import create_app
from converter.messages import ConvertError
from converter.settings import Settings

SITE = 'https://www.multiconvertlab.com'
DOCX_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeEngine:
    def __init__(self):
        self.gate: threading.Event | None = None
        self.error: Exception | None = None
        self.sleep_cmd = False
        self.runs = 0

    def _go(self, work, name, run):
        self.runs += 1
        if self.gate:
            self.gate.wait(20)
        if self.sleep_cmd:
            run([sys.executable, '-c', 'import time; time.sleep(60)'], work)
        if self.error:
            raise self.error
        out = work / name
        out.write_bytes(b'RESULT')
        return out

    def to_pdf(self, src, kind, work, run):
        return self._go(work, 'out.pdf', run)

    def to_word(self, src, work, run):
        return self._go(work, 'out.docx', run)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    return tmp_path / 'mcl-jobs'


@pytest.fixture
def engine():
    e = FakeEngine()
    yield e
    if e.gate:
        e.gate.set()


@pytest.fixture
def clock():
    return Clock()


def make_client(engine, clock, **kw):
    settings = Settings(allowed_origins=(SITE, 'http://localhost:3000'), **kw)
    return TestClient(create_app(settings, engine, clock))


@pytest.fixture
def client(root, engine, clock):
    with make_client(engine, clock) as c:
        try:
            yield c
        finally:
            if engine.gate:  # let a blocked fake job end before the app shuts down
                engine.gate.set()


def post(client, data: bytes, name='a.docx', tool='to-pdf', origin=SITE, ip=None):
    headers = {}
    if origin:
        headers['Origin'] = origin
    if ip:
        headers['True-Client-IP'] = ip
    return client.post('/jobs', files={'file': (name, data)}, data={'tool': tool}, headers=headers)


def wait_for(client, job_id, state, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        body = client.get(f'/jobs/{job_id}').json()
        if body.get('state') == state:
            return body
        time.sleep(0.05)
    raise AssertionError(f'never reached {state}: {body}')


@pytest.fixture
def make_zip_file(tmp_path):
    import zipfile

    def build():
        p = tmp_path / 'bad.docx'
        with zipfile.ZipFile(p, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('[Content_Types].xml', '<Types>' + 'a' * 2000 + '</Types>')
        raw = bytearray(p.read_bytes())
        raw[60:70] = bytes([255]) * 10  # damage the deflate stream
        return bytes(raw)

    return build


@pytest.fixture
def docx_bytes(make_docx):
    return make_docx().read_bytes()


def test_health(client):
    assert client.get('/health').json() == {'ok': True}


def test_post_requires_allowed_origin(client, docx_bytes):
    for origin in (None, 'https://evil.example'):
        r = post(client, docx_bytes, origin=origin)
        assert r.status_code == 403 and r.json() == {'message': messages.ORIGIN}


def test_cors_preflight_allows_site(client):
    r = client.options(
        '/jobs',
        headers={'Origin': SITE, 'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'content-type'},
    )
    assert r.status_code == 200
    assert r.headers['access-control-allow-origin'] == SITE
    bad = client.options('/jobs', headers={'Origin': 'https://evil.example', 'Access-Control-Request-Method': 'POST'})
    assert 'access-control-allow-origin' not in bad.headers


def test_error_responses_carry_cors_header(client, docx_bytes):
    r = post(client, docx_bytes, tool='to-word')
    assert r.headers['access-control-allow-origin'] == SITE


def test_too_big_upload(client, root):
    r = post(client, b'0' * 20_000_001)
    assert r.status_code == 413 and r.json() == {'message': messages.TOO_BIG_UPLOAD}
    assert list(root.iterdir()) == []


def test_too_big_by_content_length_refused_early(client, root):
    r = post(client, b'0' * 22_000_000)
    assert r.status_code == 413 and r.json() == {'message': messages.TOO_BIG_UPLOAD}
    assert list(root.iterdir()) == []


def test_wrong_type_each_tool(client, root, make_pdf, docx_bytes):
    r = post(client, make_pdf().read_bytes(), name='a.pdf', tool='to-pdf')
    assert r.status_code == 415 and r.json() == {'message': messages.WRONG_TYPE_PDF}
    r = post(client, docx_bytes, tool='to-word')
    assert r.status_code == 415 and r.json() == {'message': messages.WRONG_TYPE_WORD}
    assert list(root.iterdir()) == []


def test_unreadable_and_bad_tool(client, root, docx_bytes):
    r = post(client, b'hello', name='a.docx')
    assert r.status_code == 415 and r.json() == {'message': messages.UNREADABLE}
    r = post(client, docx_bytes, tool='nope')
    assert r.status_code == 400
    assert list(root.iterdir()) == []


def test_31_page_pdf_refused_before_queue(client, root, engine, make_pdf):
    r = post(client, make_pdf(pages=31).read_bytes(), name='a.pdf', tool='to-word')
    assert r.status_code == 422 and r.json() == {'message': messages.TOO_MANY_PAGES}
    assert list(root.iterdir()) == []
    assert engine.runs == 0


def test_protected_pdf_refused(client, make_pdf):
    r = post(client, make_pdf(password='x').read_bytes(), name='a.pdf', tool='to-word')
    assert r.status_code == 422 and r.json() == {'message': messages.PROTECTED}


def test_flow_done_and_download(client, root, docx_bytes):
    r = post(client, docx_bytes)
    assert r.status_code == 202
    body = r.json()
    assert body['position'] == 0 and body['estimate_s'] == 9  # 6 + 3 * 1 MB (rounded up)
    wait_for(client, body['id'], 'done')
    f = client.get(f'/jobs/{body["id"]}/file')
    assert f.status_code == 200 and f.content == b'RESULT'
    assert f.headers['content-type'] == 'application/pdf'
    assert f.headers['content-disposition'] == 'attachment; filename="result.pdf"'
    assert client.get(f'/jobs/{body["id"]}').status_code == 404
    assert list(root.iterdir()) == []


def test_to_word_result_and_estimate(client, make_pdf):
    r = post(client, make_pdf(pages=3).read_bytes(), name='a.pdf', tool='to-word')
    assert r.status_code == 202 and r.json()['estimate_s'] == 17  # 4 * 3 + 5
    wait_for(client, r.json()['id'], 'done')
    f = client.get(f'/jobs/{r.json()["id"]}/file')
    assert f.headers['content-type'] == DOCX_TYPE
    assert f.headers['content-disposition'] == 'attachment; filename="result.docx"'


def test_result_once_then_gone(client, docx_bytes):
    jid = post(client, docx_bytes).json()['id']
    wait_for(client, jid, 'done')
    assert client.get(f'/jobs/{jid}/file').status_code == 200
    r = client.get(f'/jobs/{jid}/file')
    assert r.status_code == 404 and r.json() == {'message': messages.GONE}


def test_file_not_done_is_409(client, engine, docx_bytes):
    engine.gate = threading.Event()
    jid = post(client, docx_bytes).json()['id']
    r = client.get(f'/jobs/{jid}/file')
    assert r.status_code == 409 and r.json() == {'message': messages.GONE}
    assert client.get('/jobs/unknown/file').status_code == 404


def test_position_counts_jobs_ahead(client, engine, docx_bytes):
    engine.gate = threading.Event()
    a = post(client, docx_bytes).json()
    wait_for(client, a['id'], 'working')
    b = post(client, docx_bytes).json()
    c = post(client, docx_bytes).json()
    assert (b['position'], c['position']) == (1, 2)
    assert client.get(f'/jobs/{b["id"]}').json() == {'state': 'queued', 'position': 1}
    assert client.get(f'/jobs/{c["id"]}').json() == {'state': 'queued', 'position': 2}
    assert client.get(f'/jobs/{a["id"]}').json() == {'state': 'working'}
    engine.gate.set()
    wait_for(client, c['id'], 'done')


def test_queue_full_busy(client, engine, docx_bytes):
    engine.gate = threading.Event()
    a = post(client, docx_bytes).json()
    wait_for(client, a['id'], 'working')
    for _ in range(5):
        assert post(client, docx_bytes).status_code == 202
    r = post(client, docx_bytes)
    assert r.status_code == 503 and r.json() == {'message': messages.BUSY}


def test_rate_limit_21st_file(root, engine, clock, docx_bytes, make_pdf):
    with make_client(engine, clock, max_waiting=100) as client:
        for _ in range(5):  # refused uploads do not count
            assert post(client, make_pdf().read_bytes(), name='a.pdf', ip='1.1.1.1').status_code == 415
        for _ in range(20):
            assert post(client, docx_bytes, ip='1.1.1.1').status_code == 202
        r = post(client, docx_bytes, ip='1.1.1.1')
        assert r.status_code == 429 and r.json() == {'message': messages.RATE}
        assert post(client, docx_bytes, ip='2.2.2.2').status_code == 202
        clock.t += 3601
        assert post(client, docx_bytes, ip='1.1.1.1').status_code == 202


def test_client_ip_from_forwarded_for(root, engine, clock, docx_bytes):
    settings = Settings(allowed_origins=(SITE,), rate_per_hour=1, max_waiting=100)
    with TestClient(create_app(settings, engine, clock)) as client:
        h = {'Origin': SITE, 'X-Forwarded-For': '9.9.9.9, 10.0.0.1'}
        files = {'file': ('a.docx', docx_bytes)}
        assert client.post('/jobs', files=files, data={'tool': 'to-pdf'}, headers=h).status_code == 202
        assert client.post('/jobs', files=files, data={'tool': 'to-pdf'}, headers=h).status_code == 429


def test_failed_job_message(client, engine, docx_bytes):
    engine.error = ConvertError(messages.TOO_BIG_MEMORY, 422)
    jid = post(client, docx_bytes).json()['id']
    body = wait_for(client, jid, 'failed')
    assert body == {'state': 'failed', 'message': messages.TOO_BIG_MEMORY}
    assert client.get(f'/jobs/{jid}/file').status_code == 409


def test_unexpected_error_is_unreadable_and_logs_type_only(client, engine, docx_bytes, caplog):
    caplog.set_level(logging.INFO)
    engine.error = RuntimeError('/secret/path/leak')
    jid = post(client, docx_bytes).json()['id']
    assert wait_for(client, jid, 'failed')['message'] == messages.UNREADABLE
    assert 'RuntimeError' in caplog.text and 'leak' not in caplog.text
    assert 'result=failed:UNREADABLE' in caplog.text


def test_cancel_queued_removes(client, engine, root, docx_bytes):
    engine.gate = threading.Event()
    a = post(client, docx_bytes).json()
    wait_for(client, a['id'], 'working')
    b = post(client, docx_bytes).json()
    assert client.delete(f'/jobs/{b["id"]}').status_code == 204
    assert client.get(f'/jobs/{b["id"]}').status_code == 404
    assert not (root / b['id']).exists()
    c = post(client, docx_bytes).json()
    assert c['position'] == 1
    assert client.delete('/jobs/unknown').status_code == 204


def test_cancel_running_kills_and_cleans(client, engine, root, docx_bytes):
    engine.sleep_cmd = True
    a = post(client, docx_bytes).json()
    wait_for(client, a['id'], 'working')
    b = post(client, docx_bytes).json()
    engine.sleep_cmd = False
    assert client.delete(f'/jobs/{a["id"]}').status_code == 204
    assert not (root / a['id']).exists()
    assert client.get(f'/jobs/{a["id"]}').status_code == 404
    wait_for(client, b['id'], 'done')


def test_sweeper_removes_old_jobs(client, root, clock, docx_bytes):
    jid = post(client, docx_bytes).json()['id']
    wait_for(client, jid, 'done')
    (root / 'stray').mkdir()
    clock.t += 601
    client.app.state.store.sweep()
    assert client.get(f'/jobs/{jid}').status_code == 404
    assert list(root.iterdir()) == []


def test_startup_empties_jobs_root(root, engine, clock):
    (root / 'old-job').mkdir(parents=True)
    (root / 'old-job' / 'x').write_text('x')
    with make_client(engine, clock):
        assert root.is_dir() and list(root.iterdir()) == []


def test_no_filename_in_logs(client, engine, docx_bytes, make_pdf, caplog):
    caplog.set_level(logging.DEBUG)
    r = post(client, make_pdf().read_bytes(), name='secret-plan.pdf')
    assert r.status_code == 415
    jid = post(client, docx_bytes, name='secret-plan.docx').json()['id']
    wait_for(client, jid, 'done')
    client.get(f'/jobs/{jid}/file')
    assert 'secret-plan' not in caplog.text
    assert 'tool=to-pdf kind=docx' in caplog.text and 'result=done' in caplog.text


def test_damaged_upload_is_unreadable_not_500(client, root, make_zip_file):
    data = make_zip_file()
    r = post(client, data)
    assert r.status_code == 415 and r.json() == {'message': messages.UNREADABLE}
    assert r.headers['access-control-allow-origin'] == SITE
    assert list(root.iterdir()) == []


def test_two_downloads_one_file_one_gone(client, docx_bytes):
    jid = post(client, docx_bytes).json()['id']
    wait_for(client, jid, 'done')
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(2) as ex:
        rs = list(ex.map(lambda _: client.get(f'/jobs/{jid}/file'), range(2)))
    assert sorted(r.status_code for r in rs) == [200, 404]


def test_sweeper_skips_folder_being_downloaded(client, root, clock, docx_bytes):
    jid = post(client, docx_bytes).json()['id']
    wait_for(client, jid, 'done')
    store = client.app.state.store
    job = store.jobs[jid]
    store.remove(job)
    store.downloading[jid] = clock()
    store.sweep()
    assert (root / jid).is_dir()


def test_fourth_parallel_upload_is_busy(client, root, docx_bytes):
    store = client.app.state.store
    store.uploading.update({'x1', 'x2', 'x3'})
    r = post(client, docx_bytes)
    assert r.status_code == 503 and r.json() == {'message': messages.BUSY}
    store.uploading.clear()
    assert list(root.iterdir()) == []


def test_chunked_upload_over_cap_is_413(client, root):
    nl = bytes([13, 10])
    b = b'--bnd'
    head = (
        b + nl + b'Content-Disposition: form-data; name="tool"' + nl + nl + b'to-pdf' + nl
        + b + nl + b'Content-Disposition: form-data; name="file"; filename="a.docx"' + nl + nl
    )

    def body():  # a generator has no Content-Length: sent chunked
        yield head
        for _ in range(21):
            yield b'0' * 1_000_000
        yield nl + b + b'--' + nl

    r = client.post('/jobs', content=body(), headers={'Origin': SITE, 'Content-Type': 'multipart/form-data; boundary=bnd'})
    assert r.status_code == 413 and r.json() == {'message': messages.TOO_BIG_UPLOAD}
    assert list(root.iterdir()) == []


def test_range_request_still_cleans_up(client, root, clock, docx_bytes):
    jid = post(client, docx_bytes).json()['id']
    wait_for(client, jid, 'done')
    r = client.get(f'/jobs/{jid}/file', headers={'Range': 'bytes=999-'})
    assert r.status_code == 200 and r.content == b'RESULT'
    assert list(root.iterdir()) == []


def test_stuck_download_folder_is_swept_after_keep_s(client, root, clock, docx_bytes):
    jid = post(client, docx_bytes).json()['id']
    wait_for(client, jid, 'done')
    store = client.app.state.store
    store.remove(store.jobs[jid])
    store.downloading[jid] = clock()
    clock.t += 601
    store.sweep()
    assert list(root.iterdir()) == [] and store.downloading == {}


def test_catch_all_in_route_is_unreadable(client, root, docx_bytes, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('x')

    monkeypatch.setattr('converter.app.detect_kind', boom)
    r = post(client, docx_bytes)
    assert r.status_code == 415 and r.json() == {'message': messages.UNREADABLE}
    assert r.headers['access-control-allow-origin'] == SITE
    assert list(root.iterdir()) == []


def test_slow_upload_times_out(root, engine, clock):
    import asyncio

    nl = bytes([13, 10])
    head = b'--bnd' + nl + b'Content-Disposition: form-data; name="file"; filename="a.docx"' + nl + nl + b'abc'
    settings = Settings(allowed_origins=(SITE,), upload_timeout_s=0.3)
    app = create_app(settings, engine, clock)
    sent = []
    calls = {'n': 0}

    async def receive():
        calls['n'] += 1
        if calls['n'] == 1:
            return {'type': 'http.request', 'body': head, 'more_body': True}
        await asyncio.sleep(5)
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message):
        sent.append(message)

    scope = {
        'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'POST', 'path': '/jobs',
        'raw_path': b'/jobs', 'query_string': b'', 'root_path': '', 'scheme': 'http', 'server': ('t', 80),
        'client': ('1.2.3.4', 1),
        'headers': [(b'origin', SITE.encode()), (b'content-type', b'multipart/form-data; boundary=bnd')],
        'state': {},
    }

    async def go():
        app.state.store.reset_root()
        await app(scope, receive, send)

    start = time.time()
    asyncio.run(go())
    assert time.time() - start < 3
    assert sent[0]['status'] == 408
    assert messages.UPLOAD_SLOW.encode() in sent[1]['body']
    assert list(root.iterdir()) == [] and app.state.store.uploading == set()


def test_files_are_gone_within_ten_minutes_of_the_job_ending():
    from converter.app import SWEEP_EVERY_S
    from converter.settings import load_settings

    assert load_settings().keep_s + SWEEP_EVERY_S <= 600


def test_stuck_download_counts_from_the_end_of_the_conversion(client, root, clock, docx_bytes, monkeypatch):
    class NoCleanup:  # the download "never finishes": its cleanup never runs
        def __init__(self, *a, **k):
            pass

        async def __call__(self):
            pass

    monkeypatch.setattr('converter.app.BackgroundTask', NoCleanup)
    jid = post(client, docx_bytes).json()['id']
    wait_for(client, jid, 'done')
    store = client.app.state.store
    finished = store.jobs[jid].finished_at
    clock.t += 500  # the download starts late
    assert client.get(f'/jobs/{jid}/file').status_code == 200
    assert store.downloading[jid] == finished
    clock.t = finished + store.settings.keep_s + 1
    store.sweep()
    assert list(root.iterdir()) == [] and store.downloading == {}
