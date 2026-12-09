import zipfile
from pathlib import Path

import pymupdf
import pytest

OLE2 = bytes.fromhex('D0CF11E0A1B11AE1') + b'\x00' * 64


def make_zip(path: Path, entries: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, 'w') as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return path


@pytest.fixture
def make_docx(tmp_path):
    def build(name='a.docx'):
        return make_zip(tmp_path / name, {'[Content_Types].xml': '<Types><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>', 'word/document.xml': '<w/>'})
    return build


@pytest.fixture
def make_xlsx(tmp_path):
    def build(name='a.xlsx'):
        return make_zip(tmp_path / name, {'[Content_Types].xml': '<Types><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>', 'xl/workbook.xml': '<w/>'})
    return build


@pytest.fixture
def make_pptx(tmp_path):
    def build(name='a.pptx'):
        return make_zip(tmp_path / name, {'[Content_Types].xml': '<Types><Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/></Types>', 'ppt/presentation.xml': '<p/>'})
    return build


@pytest.fixture
def make_odf(tmp_path):
    def build(mime, name='a.odt'):
        return make_zip(tmp_path / name, {'mimetype': mime, 'content.xml': '<c/>'})
    return build


@pytest.fixture
def make_epub(tmp_path):
    def build(name='a.epub'):
        return make_zip(tmp_path / name, {'mimetype': 'application/epub+zip', 'META-INF/container.xml': '<c/>'})
    return build


@pytest.fixture
def make_pdf(tmp_path):
    def build(pages=1, password=None, name='a.pdf'):
        doc = pymupdf.open()
        for _ in range(pages):
            doc.new_page()
        path = tmp_path / name
        if password:
            doc.save(str(path), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password)
        else:
            doc.save(str(path))
        doc.close()
        return path
    return build


@pytest.fixture
def write_bytes(tmp_path):
    def build(data: bytes, name='x.bin'):
        p = tmp_path / name
        p.write_bytes(data)
        return p
    return build
