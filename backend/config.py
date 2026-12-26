"""Application settings loaded from environment / .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    supabase_service_role_key: str
    jwt_secret: str
    jwt_expire_hours: int
    allowed_origins: list[str]

    @property
    def is_supabase_configured(self) -> bool:
        return bool(
            self.supabase_url
            and self.supabase_service_role_key
            and "your-service-role" not in self.supabase_service_role_key
        )


def get_settings() -> Settings:
    raw_origins = os.getenv(
        "ALLOWED_ORIGINS",
        "https://grunarin.github.io,https://thepudom.ac.th,http://localhost:5500,http://127.0.0.1:5500,http://localhost:8080,http://127.0.0.1:8080",
    )
    origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    return Settings(
        supabase_url=(os.getenv("SUPABASE_URL") or "").rstrip("/"),
        supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "",
        jwt_secret=os.getenv("JWT_SECRET") or "dev-only-insecure-secret-change-me",
        jwt_expire_hours=int(os.getenv("JWT_EXPIRE_HOURS") or "12"),
        allowed_origins=origins,
    )
