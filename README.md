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

## How it works

- `POST /jobs` (multipart `file`, `tool` = `to-pdf` | `to-word`) → `{id, position, estimate_s}`; `GET /jobs/{id}` → state; `GET /jobs/{id}/file` → the result (then deleted); `DELETE /jobs/{id}` stops it; `GET /health`.
- One conversion at a time, at most 5 waiting, 20 files per hour per visitor, uploads up to 20 MB, PDF → Word up to 30 pages.
- Each conversion runs in a child process with a 180 s limit and a 430 MB memory limit for the whole process tree.
- Files live in a temporary folder that is deleted after download, on Stop, on failure, and in any case within 10 minutes of the conversion ending. File names are never logged.
- LibreOffice (Office → PDF), pandoc 3.14 with `--sandbox` (EPUB → Word, then LibreOffice), pdf2docx (PDF → Word).
- The Docker build runs the whole test suite inside the image (real LibreOffice, pandoc and pdf2docx); a failing test stops the deploy.

## Measured on Render free (512 MB, Frankfurt, Dec 9, 2026)

| File | Result | Time |
|---|---|---|
| DOCX 1.3 MB, 3 pages | PDF | 9–11 s |
| DOCX 18 MB, 60 pages, 15 photos | PDF | 56 s |
| XLSX 5,000 rows | PDF | 13 s |
| EPUB, 20 chapters | PDF | 14 s |
| PDF 10 text pages | DOCX | 37 s |
| XLSX 50,000 rows | stopped: too big (server stays up) | 42 s |
| DOCX "zip bomb" (1.5 GB inside) | stopped: too big (server stays up) | 51 s |
| PDF 31 pages / password PDF / file over 20 MB | refused at upload | < 2 s |

## Licence

AGPL-3.0, see `LICENSE`. This server uses PyMuPDF (AGPL-3.0) and pdf2docx (GPL-3.0), so the whole project is published under the AGPL.
