import zipfile
from pathlib import Path
from typing import Literal

from converter import messages
from converter.messages import ConvertError

Kind = Literal['docx', 'xlsx', 'pptx', 'odt', 'ods', 'odp', 'epub', 'doc', 'xls', 'ppt', 'rtf', 'pdf']

OLE2_MAGIC = bytes.fromhex('D0CF11E0A1B11AE1')
ZIP_MAGICS = (b'PK\x03\x04', b'PK\x05\x06')
ODF_TYPES: dict[str, Kind] = {
    'application/vnd.oasis.opendocument.text': 'odt',
    'application/vnd.oasis.opendocument.spreadsheet': 'ods',
    'application/vnd.oasis.opendocument.presentation': 'odp',
}
OLE2_EXTENSIONS: dict[str, Kind] = {'.doc': 'doc', '.xls': 'xls', '.ppt': 'ppt'}
OOXML_EXTENSIONS = {'.docx', '.xlsx', '.pptx'}


def _unreadable() -> ConvertError:
    return ConvertError(messages.UNREADABLE, 415)


def _zip_kind(path: Path) -> Kind:
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if 'mimetype' in names:
                info = z.getinfo('mimetype')
                if info.file_size <= 200:
                    mime = z.read('mimetype').decode('ascii', 'ignore').strip()
                    if mime == 'application/epub+zip':
                        return 'epub'
                    if mime in ODF_TYPES:
                        return ODF_TYPES[mime]
            if '[Content_Types].xml' in names:
                if any(n.startswith('word/') for n in names):
                    return 'docx'
                if any(n.startswith('xl/') for n in names):
                    return 'xlsx'
                if any(n.startswith('ppt/') for n in names):
                    return 'pptx'
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, RuntimeError):
        pass
    raise _unreadable()


def detect_kind(path: Path, filename: str) -> Kind:
    with open(path, 'rb') as f:
        head = f.read(8)
    if head.startswith(b'%PDF-'):
        return 'pdf'
    if head.startswith(b'{\rtf'):
        return 'rtf'
    if head.startswith(ZIP_MAGICS):
        return _zip_kind(path)
    if head == OLE2_MAGIC:
        ext = Path(filename).suffix.lower()
        if ext in OLE2_EXTENSIONS:
            return OLE2_EXTENSIONS[ext]
        if ext in OOXML_EXTENSIONS:
            # A password-protected Office file is an OLE2 container with an .docx/.xlsx/.pptx name.
            raise ConvertError(messages.PROTECTED, 422)
        raise _unreadable()
    raise _unreadable()
