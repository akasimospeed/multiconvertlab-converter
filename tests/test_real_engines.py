"""Real LibreOffice / pandoc / pdf2docx runs. Skipped where they are not
installed (Windows dev); they run inside the Docker image at build time."""

import shutil
import threading
from functools import partial
from pathlib import Path

import pymupdf
import pytest

from converter.engines import RealEngine
from converter.runner import run_limited

DATA = Path(__file__).parent / 'data'

needs_tools = pytest.mark.skipif(
    shutil.which('soffice') is None or shutil.which('pandoc') is None,
    reason='LibreOffice and pandoc only exist in the Docker image',
)


def _run(cmd, cwd):
    run_limited(
        cmd, cwd=cwd, timeout_s=120, memory_limit=430_000_000,
        cancel=threading.Event(),
    )


def _work(tmp_path: Path, name: str) -> Path:
    work = tmp_path / name
    work.mkdir()
    return work


def _pdf_text(path: Path) -> str:
    with pymupdf.open(path) as doc:
        return ''.join(page.get_text() for page in doc)


@needs_tools
def test_docx_to_pdf_keeps_text_and_scripts(tmp_path):
    import docx  # python-docx, installed with pdf2docx

    work = _work(tmp_path, 'job')
    src = work / 'input.docx'
    d = docx.Document()
    d.add_paragraph('Hello converter')
    d.add_paragraph('مرحبا بالعالم')
    d.add_paragraph('你好世界')
    d.save(src)
    out = RealEngine().to_pdf(src, 'docx', work, _run)
    text = _pdf_text(out)
    assert 'Hello converter' in text
    # Arabic may come back shaped (presentation forms) or in visual order.
    assert any('؀' <= c <= 'ۿ' or 'ﹰ' <= c <= '﻿' for c in text)
    assert '你好世界' in text


@needs_tools
def test_pandoc_reads_the_sample_epub(tmp_path):
    """Shows pandoc's own error text if the EPUB step breaks."""
    import subprocess

    src = tmp_path / 'input.epub'
    shutil.copy(DATA / 'book.epub', src)
    from converter.engines import _pandoc_cmd

    r = subprocess.run(
        _pandoc_cmd(src, tmp_path / 'book.docx'),
        capture_output=True, text=True, cwd=tmp_path,
    )
    version = subprocess.run(['pandoc', '--version'], capture_output=True, text=True).stdout.splitlines()[0]
    assert r.returncode == 0, f'{version}: {r.stderr[-1500:]}'


@needs_tools
def test_epub_to_pdf(tmp_path):
    work = _work(tmp_path, 'job')
    src = work / 'input.epub'
    shutil.copy(DATA / 'book.epub', src)
    out = RealEngine().to_pdf(src, 'epub', work, _run)
    assert 'Chapter 1' in _pdf_text(out)


@needs_tools
def test_pdf_to_word(tmp_path):
    import docx

    work = _work(tmp_path, 'job')
    src = work / 'input.pdf'
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), 'Editable again')
    doc.save(src)
    doc.close()
    out = RealEngine().to_word(src, work, _run)
    text = '\n'.join(p.text for p in docx.Document(out).paragraphs)
    assert 'Editable again' in text


@needs_tools
def test_soffice_tree_is_gone_after_run(tmp_path):
    import psutil

    work = _work(tmp_path, 'job')
    src = work / 'input.docx'
    import docx

    d = docx.Document()
    d.add_paragraph('x')
    d.save(src)
    RealEngine().to_pdf(src, 'docx', work, _run)
    left = [
        p for p in psutil.process_iter(['name'])
        if p.info['name'] and p.info['name'].startswith('soffice')
    ]
    assert left == []
