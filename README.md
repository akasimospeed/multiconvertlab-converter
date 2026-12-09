# MultiConvertLab converter

A small public Python server (FastAPI) that turns Word, Excel, PowerPoint and EPUB files into PDF, and PDF files into Word.

Used by https://www.multiconvertlab.com

## Tests

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/Scripts/python -m pytest -q
```

(On Linux or macOS use `.venv/bin/python`.)

## Licence

AGPL-3.0, see `LICENSE`. This server uses PyMuPDF (AGPL-3.0) and pdf2docx (GPL-3.0), so the whole project is published under the AGPL.
