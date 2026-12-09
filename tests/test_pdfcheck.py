import pytest

from converter import messages
from converter.messages import ConvertError
from converter.pdfcheck import check_pdf


def test_counts_pages(make_pdf):
    assert check_pdf(make_pdf(3), 30) == 3


def test_30_pages_ok(make_pdf):
    assert check_pdf(make_pdf(30), 30) == 30


def test_31_pages_refused(make_pdf):
    with pytest.raises(ConvertError) as e:
        check_pdf(make_pdf(31), 30)
    assert e.value.message == messages.TOO_MANY_PAGES
    assert e.value.status == 422


def test_password_pdf_refused(make_pdf):
    with pytest.raises(ConvertError) as e:
        check_pdf(make_pdf(1, password='secret'), 30)
    assert e.value.message == messages.PROTECTED
    assert e.value.status == 422


def test_broken_pdf_unreadable(write_bytes):
    with pytest.raises(ConvertError) as e:
        check_pdf(write_bytes(b'%PDF-1.7\njunk junk junk', 'b.pdf'), 30)
    assert e.value.message == messages.UNREADABLE
    assert e.value.status == 422
