# MultiConvertLab converter: LibreOffice, pandoc and pdf2docx behind a small API.
FROM python:3.12-slim AS base

ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends \
      tini \
      libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
      fonts-dejavu-core fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea \
      fonts-noto-core fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

# pandoc runs with --sandbox (untrusted EPUBs). Debian's pandoc keeps its data
# files on disk, which the sandbox can't open; the official build has them
# built in. Pinned version, checked by SHA-256.
ARG PANDOC_VERSION=3.14
ARG PANDOC_SHA256=dedb81f20345b76d7168ba551d90abceb707977fece789a79874094fe3833915
RUN python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/jgm/pandoc/releases/download/${PANDOC_VERSION}/pandoc-${PANDOC_VERSION}-1-amd64.deb', '/tmp/pandoc.deb')" \
    && echo "${PANDOC_SHA256}  /tmp/pandoc.deb" | sha256sum -c - \
    && dpkg -i /tmp/pandoc.deb && rm /tmp/pandoc.deb && pandoc --version | head -1

WORKDIR /app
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
