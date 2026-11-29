"""Application configuration and secret key management."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet


BACKEND_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_ROOT.parent


def _resolve_data_dir() -> Path:
    env_dir = os.environ.get("PETLIBRO_DATA_DIR")
    path = Path(env_dir) if env_dir else BACKEND_ROOT / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load_or_create_secret_key(data_dir: Path) -> bytes:
    env_key = os.environ.get("PETLIBRO_SECRET_KEY")
    if env_key:
        return env_key.strip().encode("ascii")

    key_file = data_dir / ".secret_key"
    if key_file.exists():
        raw = key_file.read_text(encoding="ascii").strip()
        if raw:
            return raw.encode("ascii")

    generated = Fernet.generate_key()
    key_file.write_text(generated.decode("ascii"), encoding="ascii")
    return generated


@dataclass
class Settings:
    data_dir: Path
    database_url: str
    secret_key: bytes
    poll_interval_seconds: int
    enable_background_poller: bool
    frontend_dist_dir: Path
    cors_origins: list[str]

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = _resolve_data_dir()
        db_url = os.environ.get("PETLIBRO_DATABASE_URL")
        if not db_url:
            sqlite_path = (data_dir / "petlibro_uni.db").as_posix()
            db_url = f"sqlite+aiosqlite:///{sqlite_path}"

        secret_key = _load_or_create_secret_key(data_dir)
        poll_interval = int(os.environ.get("PETLIBRO_POLL_INTERVAL_SECONDS", "30"))
        enable_poller = os.environ.get("PETLIBRO_ENABLE_POLLER", "true").lower() in (
            "1",
            "true",
            "yes",
        )
        frontend_dist = Path(
            os.environ.get("PETLIBRO_FRONTEND_DIST", str(PROJECT_ROOT / "frontend" / "dist"))
        )
        cors_raw = os.environ.get(
            "PETLIBRO_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000",
        )
        cors_origins = [o.strip() for o in cors_raw.split(",") if o.strip()]

        return cls(
            data_dir=data_dir,
            database_url=db_url,
            secret_key=secret_key,
            poll_interval_seconds=poll_interval,
            enable_background_poller=enable_poller,
            frontend_dist_dir=frontend_dist,
            cors_origins=cors_origins,
        )


settings = Settings.from_env()
