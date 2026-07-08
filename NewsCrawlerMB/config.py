import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

CONFIG = {
    "lookback_hours": 26,
    "category_max_items": 3,
    "total_max_items": 21,
    "min_score": 55,
    "dedup_similarity_threshold": 0.8,
    "summary_max_chars": 100,
    "telegram_max_chars": 3500,
    "telegram_max_messages": 2,
    "telegram_sleep_seconds": 0.7,
    "disable_web_page_preview": True,
    "save_logs": True,
    "naver_display": 10,
    "naver_start": 1,
    "naver_end": 100,
    "naver_sleep_sec": 0.1,
    "openai_model": "gpt-4o-mini",
    "openai_timeout": 30,
    "ai_category": "금융권 AI",
}

LOGS_DIR = BASE_DIR / "logs"


@dataclass
class Article:
    category: str
    title: str
    press: str
    press_domain: str
    link: str
    description: str
    pub_date: str
    query: str = ""
    importance_score: float = 0.0
    summary: str = ""

    @property
    def pub_datetime(self) -> datetime | None:
        try:
            return datetime.strptime(self.pub_date, "%Y-%m-%d %H:%M")
        except ValueError:
            return None


def load_env() -> None:
    load_dotenv(BASE_DIR / ".env", override=True)


def get_env(key: str, default: str = "") -> str:
    return (os.getenv(key) or default).strip()


def ensure_logs_dir() -> Path:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    return LOGS_DIR
