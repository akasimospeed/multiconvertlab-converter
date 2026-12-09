import pytest

from converter import messages
from converter.messages import ConvertError
from converter.sniff import detect_kind

OLE2 = bytes.fromhex('D0CF11E0A1B11AE1') + b'\x00' * 64


def test_ooxml_kinds_by_content(make_docx, make_xlsx, make_pptx):
    assert detect_kind(make_docx('wrong.xlsx'), 'wrong.xlsx') == 'docx'
    assert detect_kind(make_xlsx('wrong.docx'), 'wrong.docx') == 'xlsx'
    assert detect_kind(make_pptx('noext'), 'noext') == 'pptx'


def test_odf_kinds_by_mimetype_entry(make_odf):
    assert detect_kind(make_odf('application/vnd.oasis.opendocument.text'), 'a.odt') == 'odt'
    assert detect_kind(make_odf('application/vnd.oasis.opendocument.spreadsheet', 'b.x'), 'b.x') == 'ods'
    assert detect_kind(make_odf('application/vnd.oasis.opendocument.presentation', 'c.x'), 'c.x') == 'odp'


def test_epub_by_mimetype_entry(make_epub):
    assert detect_kind(make_epub('book.zip'), 'book.zip') == 'epub'


@pytest.mark.parametrize('name,kind', [('a.doc', 'doc'), ('a.XLS', 'xls'), ('a.ppt', 'ppt')])
def test_ole2_uses_extension(write_bytes, name, kind):
    assert detect_kind(write_bytes(OLE2, name), name) == kind


def test_ole2_with_ooxml_name_is_protected(write_bytes):
    with pytest.raises(ConvertError) as e:
        detect_kind(write_bytes(OLE2, 'a.docx'), 'a.docx')
    assert e.value.message == messages.PROTECTED
    assert e.value.status == 422


def test_ole2_with_other_name_is_unreadable(write_bytes):
    with pytest.raises(ConvertError) as e:
        detect_kind(write_bytes(OLE2, 'a.txt'), 'a.txt')
    assert e.value.message == messages.UNREADABLE
    assert e.value.status == 415


def test_rtf_and_pdf_magic(write_bytes):
    rtf = b'{\\rtf1\\ansi hello}'
    assert rtf[1:2] == bytes([92])
    assert detect_kind(write_bytes(rtf, 'x.bin'), 'x.bin') == 'rtf'
    assert detect_kind(write_bytes(b'%PDF-1.7 rest', 'x.dat'), 'x.dat') == 'pdf'


def test_unknown_is_unreadable(write_bytes):
    with pytest.raises(ConvertError) as e:
        detect_kind(write_bytes(bytes(range(1, 201)), 'a.docx'), 'a.docx')
    assert e.value.message == messages.UNREADABLE
    assert e.value.status == 415


def test_zip_without_office_parts_is_unreadable(tmp_path):
    from tests.conftest import make_zip
    p = make_zip(tmp_path / 'a.docx', {'readme.txt': 'hi'})
    with pytest.raises(ConvertError) as e:
        detect_kind(p, 'a.docx')
    assert e.value.message == messages.UNREADABLE
    assert e.value.status == 415


def test_corrupt_zip_is_unreadable(write_bytes):
    with pytest.raises(ConvertError) as e:
        detect_kind(write_bytes(b'PK\x03\x04' + b'junk' * 50, 'a.docx'), 'a.docx')
    assert e.value.message == messages.UNREADABLE
    assert e.value.status == 415


def test_empty_file_is_unreadable(write_bytes):
    with pytest.raises(ConvertError) as e:
        detect_kind(write_bytes(b'', 'e.docx'), 'e.docx')
    assert e.value.message == messages.UNREADABLE
    assert e.value.status == 415


def test_main_part_decides_over_folders(tmp_path):
    from tests.conftest import make_zip
    ct = '<Types><Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/></Types>'
    p = make_zip(tmp_path / 'a.docx', {'[Content_Types].xml': ct, 'word/x.xml': '<w/>', 'ppt/presentation.xml': '<p/>'})
    assert detect_kind(p, 'a.docx') == 'pptx'
