from pathlib import Path

import pymupdf

from converter import messages
from converter.messages import ConvertError


def check_pdf(path: Path, max_pages: int) -> int:
    try:
        doc = pymupdf.open(str(path))
    except Exception:
        raise ConvertError(messages.UNREADABLE, 422)
    try:
        if doc.needs_pass:
            raise ConvertError(messages.PROTECTED, 422)
        try:
            count = doc.page_count
        except Exception:
            raise ConvertError(messages.UNREADABLE, 422)
        if count < 1:
            raise ConvertError(messages.UNREADABLE, 422)
        if count > max_pages:
            raise ConvertError(messages.TOO_MANY_PAGES, 422)
        return count
    finally:
        doc.close()
