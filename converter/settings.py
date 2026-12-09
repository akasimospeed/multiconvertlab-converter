import os
from dataclasses import dataclass

DEFAULT_ORIGINS = (
    'https://www.multiconvertlab.com,https://multiconvertlab.com,'
    'http://localhost:3000,http://localhost:3101,http://localhost:3201'
)


@dataclass(frozen=True)
class Settings:
    allowed_origins: tuple[str, ...]
    max_bytes: int = 20_000_000
    max_pdf_pages: int = 30
    max_waiting: int = 5
    rate_per_hour: int = 20
    timeout_s: int = 180
    memory_limit: int = 430_000_000
    keep_s: int = 570  # + one sweep (30 s) = gone at most 10 minutes after the job ends
    upload_timeout_s: float = 120


def load_settings() -> Settings:
    raw = os.environ.get('ALLOWED_ORIGINS') or DEFAULT_ORIGINS
    origins = tuple(o.strip() for o in raw.split(',') if o.strip())
    return Settings(allowed_origins=origins)
