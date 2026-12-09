import sys
from pathlib import Path

import pytest

from converter import messages
from converter.engines import CLI_PATH, RealEngine


class Recorder:
    def __init__(self, outputs=()):
        self.calls = []
        self.outputs = list(outputs)

    def __call__(self, cmd, cwd):
        self.calls.append((list(cmd), cwd))
        # create the outputs that step would make
        if self.outputs:
            name = self.outputs.pop(0)
            if name:
                (cwd / name).write_bytes(b'x')


def test_docx_command(tmp_path):
    src = tmp_path / 'input.docx'
    src.write_bytes(b'x')
    run = Recorder(['input.pdf'])
    out = RealEngine().to_pdf(src, 'docx', tmp_path, run)
    assert out == tmp_path / 'input.pdf'
    cmd, cwd = run.calls[0]
    assert cwd == tmp_path
    assert cmd == [
        'soffice',
        f'-env:UserInstallation={(tmp_path / "lo-profile").as_uri()}',
        '--headless', '--norestore', '--nolockcheck',
        '--convert-to', 'pdf', '--outdir', str(tmp_path), str(src),
    ]


def test_epub_uses_reference_doc_when_set(tmp_path, monkeypatch):
    from converter.engines import _pandoc_cmd

    monkeypatch.setenv('PANDOC_REFERENCE_DOC', '/app/reference.docx')
    assert _pandoc_cmd(Path('in.epub'), Path('out.docx')) == [
        'pandoc', '--sandbox', '--reference-doc=/app/reference.docx', 'in.epub', '-o', 'out.docx',
    ]


def test_epub_runs_pandoc_then_soffice(tmp_path, monkeypatch):
    monkeypatch.delenv('PANDOC_REFERENCE_DOC', raising=False)
    src = tmp_path / 'input.epub'
    src.write_bytes(b'x')
    run = Recorder(['book.docx', 'book.pdf'])
    out = RealEngine().to_pdf(src, 'epub', tmp_path, run)
    assert out == tmp_path / 'book.pdf'
    assert run.calls[0][0] == ['pandoc', '--sandbox', str(src), '-o', str(tmp_path / 'book.docx')]
    assert run.calls[1][0][0] == 'soffice'
    assert run.calls[1][0][-1] == str(tmp_path / 'book.docx')


def test_pdf_to_word_command(tmp_path):
    src = tmp_path / 'input.pdf'
    src.write_bytes(b'x')
    run = Recorder(['out.docx'])
    out = RealEngine().to_word(src, tmp_path, run)
    assert out == tmp_path / 'out.docx'
    assert run.calls[0][0] == [sys.executable, '-I', str(CLI_PATH), str(src), str(tmp_path / 'out.docx')]


def test_missing_output_unreadable(tmp_path):
    src = tmp_path / 'input.docx'
    src.write_bytes(b'x')
    with pytest.raises(messages.ConvertError) as e:
        RealEngine().to_pdf(src, 'docx', tmp_path, Recorder([None]))
    assert e.value.message == messages.UNREADABLE
    assert e.value.status == 422
    with pytest.raises(messages.ConvertError) as e2:
        RealEngine().to_word(src, tmp_path, Recorder([None]))
    assert e2.value.message == messages.UNREADABLE
    assert e2.value.status == 422


def test_missing_pandoc_output_unreadable(tmp_path):
    src = tmp_path / 'input.epub'
    src.write_bytes(b'x')
    run = Recorder([None])
    with pytest.raises(messages.ConvertError) as e:
        RealEngine().to_pdf(src, 'epub', tmp_path, run)
    assert e.value.message == messages.UNREADABLE
    assert len(run.calls) == 1


def test_cli_runs_from_job_folder(tmp_path):
    import subprocess

    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), 'Hello world')
    doc.save(tmp_path / 'in.pdf')
    r = subprocess.run(
        [sys.executable, '-I', str(CLI_PATH), str(tmp_path / 'in.pdf'), str(tmp_path / 'out.docx')],
        cwd=tmp_path, capture_output=True,
    )
    assert r.returncode == 0, r.stderr
    assert (tmp_path / 'out.docx').is_file()


def test_cli_wrong_args_exit_2(tmp_path):
    import subprocess

    r = subprocess.run([sys.executable, '-I', str(CLI_PATH)], cwd=tmp_path, capture_output=True)
    assert r.returncode == 2
