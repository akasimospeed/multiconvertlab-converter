# MultiConvertLab converter: LibreOffice, pandoc and pdf2docx behind a small API.
FROM python:3.12-slim AS base

ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends \
      tini \
      libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
      pandoc \
      fonts-dejavu-core fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea \
      fonts-noto-core fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# pandoc runs with --sandbox (untrusted EPUBs), where it can't open its own
# data files: give it the default Word template as an explicit file.
RUN pandoc -o /app/reference.docx --print-default-data-file reference.docx
ENV PANDOC_REFERENCE_DOC=/app/reference.docx
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --create-home --uid 10001 app
COPY converter ./converter

# The test suite runs inside this image while it is built (real LibreOffice,
# pandoc and pdf2docx, and the Linux process-group kill). A failing test
# fails the build, so a broken image never goes live.
FROM base AS test
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
USER app
RUN python -m pytest -q -p no:cacheprovider && touch /tmp/tests-passed

FROM base AS final
COPY --from=test /tmp/tests-passed /tmp/tests-passed
USER app
EXPOSE 10000
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["sh", "-c", "exec uvicorn converter.app:app --host 0.0.0.0 --port ${PORT:-10000} --no-access-log"]
