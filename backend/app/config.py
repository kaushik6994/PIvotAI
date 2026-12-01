from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    mode: str
    reviewer_key: str
    manager_key: str

    @property
    def auth_required(self) -> bool:
        return bool(self.reviewer_key or self.manager_key)


def load_settings(data_dir: str | Path | None = None) -> Settings:
    # A developer's explicitly exported configuration always wins over .env.
    load_dotenv(ROOT / ".env", override=False)
    mode = os.environ.get("PIVOT_ENV", "development").strip().lower()
    if mode not in {"development", "production"}:
        raise ValueError("PIVOT_ENV must be development or production.")
    reviewer = os.environ.get("PIVOT_API_KEY", "").strip()
    manager = os.environ.get("PIVOT_MANAGER_KEY", "").strip()
    if reviewer and manager and reviewer == manager:
        raise ValueError("Reviewer and manager access keys must be different.")
    if mode == "production":
        if len(reviewer) < 32 or len(manager) < 32:
            raise ValueError("Production requires distinct PIVOT_API_KEY and PIVOT_MANAGER_KEY values, each at least 32 characters.")
    requested = Path(data_dir or os.environ.get("PIVOT_DATA_DIR", "data")).expanduser()
    if not requested.is_absolute():
        requested = ROOT / requested
    return Settings(requested, mode, reviewer, manager)
