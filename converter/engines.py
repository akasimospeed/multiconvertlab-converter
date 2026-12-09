import os
import sys
from pathlib import Path
from typing import Callable, Protocol

from converter import messages
from converter.messages import ConvertError
from converter.sniff import Kind

RunFn = Callable[[list[str], Path], None]

CLI_PATH = Path(__file__).resolve().with_name('pdf2docx_cli.py')


class Engine(Protocol):
    def to_pdf(self, src: Path, kind: Kind, work: Path, run: RunFn) -> Path: ...

    def to_word(self, src: Path, work: Path, run: RunFn) -> Path: ...


def _need(path: Path) -> Path:
    if not path.is_file():
        raise ConvertError(messages.UNREADABLE, 422)
    return path


def _soffice(src: Path, work: Path, run: RunFn) -> Path:
    work = work.resolve()
    run(
        [
            'soffice',
            f'-env:UserInstallation={(work / "lo-profile").as_uri()}',
            '--headless', '--norestore', '--nolockcheck',
            '--convert-to', 'pdf', '--outdir', str(work), str(src),
        ],
        work,
    )
    return _need(work / f'{src.stem}.pdf')


def _pandoc_cmd(src: Path, book: Path) -> list[str]:
    # --sandbox: an untrusted EPUB may not read server files or fetch URLs.
    # In sandbox mode Debian's pandoc can't open its own data files, so the
    # image makes the default reference.docx at build time (PANDOC_REFERENCE_DOC).
    cmd = ['pandoc', '--sandbox']
    ref = os.environ.get('PANDOC_REFERENCE_DOC')
    if ref:
        cmd.append(f'--reference-doc={ref}')
    return cmd + [str(src), '-o', str(book)]


class RealEngine:
    def to_pdf(self, src: Path, kind: Kind, work: Path, run: RunFn) -> Path:
        if kind == 'epub':
            book = work / 'book.docx'
            run(_pandoc_cmd(src, book), work)
            _need(book)
            src = book
        return _soffice(src, work, run)

    def to_word(self, src: Path, work: Path, run: RunFn) -> Path:
        out = work / 'out.docx'
        run([sys.executable, '-I', str(CLI_PATH), str(src), str(out)], work)
        return _need(out)
