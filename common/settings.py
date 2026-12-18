from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from common.dates import CollectWindow, compute_collect_window

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_str(key: str, default: str = "") -> str:
    return (os.getenv(key) or default).strip()


def _env_float(key: str, default: float) -> float:
    raw = _env_str(key)
    return float(raw) if raw else default


def _env_int(key: str, default: int) -> int:
    raw = _env_str(key)
    return int(raw) if raw else default


def _env_bool(key: str, default: bool) -> bool:
    raw = _env_str(key).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    search_date: str
    collect_start_date: str
    collect_end_date: str
    config_dir: Path
    results_dir: Path
    logs_dir: Path
    output_dir: Path

    title_sequence_threshold: float
    title_jaccard_threshold: float
    min_body_length_for_dedupe: int

    body_tfidf_analyzer: str
    body_tfidf_ngram_min: int
    body_tfidf_ngram_max: int
    body_tfidf_max_features: int
    body_tfidf_min_df: int
    body_tfidf_cosine_threshold: float
    body_nearest_neighbors: int
    body_dedupe_shadow_enabled: bool
    body_dedupe_shadow_threshold: float

    priority_press_bonus_weight: int

    category_top_n: int
    max_summary_articles: int
    summary_sentence_count: int
    summary_max_chars: int

    openai_model: str
    openai_timeout: int
    openai_temperature: float
    openai_min_interval_sec: float
    openai_max_retries: int
    openai_backoff_base_sec: float
    openai_backoff_max_sec: float

    max_sort_titles_per_category: int
    max_title_chars_for_ai: int
    max_body_chars_for_ai: int
    max_ai_input_chars_per_request: int

    ai_sort_max_output_tokens: int
    ai_summary_max_output_tokens: int

    max_daily_ai_calls: int
    max_daily_ai_total_tokens: int

    fallback_summary_max_chars: int

    telegram_max_chars: int
    request_delay: float

    naver_client_id: str
    naver_client_secret: str
    naver_display: int
    naver_start: int
    naver_end: int
    naver_sleep_sec: float

    openai_api_key: str
    telegram_bot_token: str
    telegram_chat_id: str

    disable_web_page_preview: bool

    pipeline_profile: str
    naver_max_retries: int
    naver_backoff_base_sec: float
    naver_backoff_max_sec: float
    naver_timeout_sec: float
    naver_max_requests: int
    naver_max_runtime_sec: float
    improved_naver_display: int
    naver_query_max_results: int
    send_partial_telegram: bool
    importance_min_score: int
    summary_bullet_max_chars: int
    ai_summary_token_reserve: int
    record_search_discovery: bool = False


def load_env() -> None:
    load_dotenv(BASE_DIR / ".env", override=True)


def load_settings() -> Settings:
    load_env()
    window: CollectWindow = compute_collect_window()
    search_date = _env_str("SEARCH_DATE") or window.run_date_label
    collect_start = _env_str("COLLECT_START_DATE") or window.start_date.isoformat()
    collect_end = _env_str("COLLECT_END_DATE") or window.end_date.isoformat()

    return Settings(
        search_date=search_date,
        collect_start_date=collect_start,
        collect_end_date=collect_end,
        config_dir=Path(_env_str("CONFIG_DIR") or str(BASE_DIR / "config")),
        results_dir=Path(_env_str("RESULTS_DIR") or str(BASE_DIR / "results")),
        logs_dir=Path(_env_str("LOGS_DIR") or str(BASE_DIR / "logs")),
        output_dir=Path(_env_str("OUTPUT_DIR") or str(BASE_DIR / "output")),
        title_sequence_threshold=_env_float("TITLE_SEQUENCE_THRESHOLD", 0.8),
        title_jaccard_threshold=_env_float("TITLE_JACCARD_THRESHOLD", 0.6),
        min_body_length_for_dedupe=_env_int("MIN_BODY_LENGTH_FOR_DEDUPE", 300),
        body_tfidf_analyzer=_env_str("BODY_TFIDF_ANALYZER", "char"),
        body_tfidf_ngram_min=_env_int("BODY_TFIDF_NGRAM_MIN", 3),
        body_tfidf_ngram_max=_env_int("BODY_TFIDF_NGRAM_MAX", 5),
        body_tfidf_max_features=_env_int("BODY_TFIDF_MAX_FEATURES", 50000),
        body_tfidf_min_df=_env_int("BODY_TFIDF_MIN_DF", 2),
        body_tfidf_cosine_threshold=_env_float("BODY_TFIDF_COSINE_THRESHOLD", 0.88),
        body_nearest_neighbors=_env_int("BODY_NEAREST_NEIGHBORS", 10),
        body_dedupe_shadow_enabled=_env_bool("BODY_DEDUPE_SHADOW_ENABLED", True),
        body_dedupe_shadow_threshold=_env_float("BODY_DEDUPE_SHADOW_THRESHOLD", 0.84),
        priority_press_bonus_weight=_env_int("PRIORITY_PRESS_BONUS_WEIGHT", 3),
        category_top_n=_env_int("CATEGORY_TOP_N", 3),
        max_summary_articles=_env_int("MAX_SUMMARY_ARTICLES", 21),
        summary_sentence_count=_env_int("SUMMARY_SENTENCE_COUNT", 3),
        summary_max_chars=_env_int("SUMMARY_MAX_CHARS", 50),
        openai_model=_env_str("OPENAI_MODEL", "gpt-4o-mini"),
        openai_timeout=_env_int("OPENAI_TIMEOUT", 30),
        openai_temperature=_env_float("OPENAI_TEMPERATURE", 0.1),
        openai_min_interval_sec=_env_float("OPENAI_MIN_INTERVAL_SEC", 1.2),
        openai_max_retries=_env_int("OPENAI_MAX_RETRIES", 3),
        openai_backoff_base_sec=_env_float("OPENAI_BACKOFF_BASE_SEC", 2.0),
        openai_backoff_max_sec=_env_float("OPENAI_BACKOFF_MAX_SEC", 60.0),
        max_sort_titles_per_category=_env_int("MAX_SORT_TITLES_PER_CATEGORY", 80),
        max_title_chars_for_ai=_env_int("MAX_TITLE_CHARS_FOR_AI", 120),
        max_body_chars_for_ai=_env_int("MAX_BODY_CHARS_FOR_AI", 7000),
        max_ai_input_chars_per_request=_env_int("MAX_AI_INPUT_CHARS_PER_REQUEST", 15000),
        ai_sort_max_output_tokens=_env_int("AI_SORT_MAX_OUTPUT_TOKENS", 2500),
        ai_summary_max_output_tokens=_env_int("AI_SUMMARY_MAX_OUTPUT_TOKENS", 300),
        max_daily_ai_calls=_env_int("MAX_DAILY_AI_CALLS", 40),
        max_daily_ai_total_tokens=_env_int("MAX_DAILY_AI_TOTAL_TOKENS", 150000),
        fallback_summary_max_chars=_env_int("FALLBACK_SUMMARY_MAX_CHARS", 300),
        telegram_max_chars=_env_int("TELEGRAM_MAX_CHARS", 4000),
        request_delay=_env_float("REQUEST_DELAY", 0.3),
        naver_client_id=_env_str("NAVER_CLIENT_ID"),
        naver_client_secret=_env_str("NAVER_CLIENT_SECRET"),
        naver_display=_env_int("NAVER_DISPLAY", 10),
        naver_start=_env_int("NAVER_START", 1),
        naver_end=_env_int("NAVER_END", 100),
        naver_sleep_sec=_env_float("NAVER_SLEEP_SEC", 0.1),
        openai_api_key=_env_str("OPENAI_API_KEY"),
        telegram_bot_token=_env_str("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_env_str("TELEGRAM_CHAT_ID"),
        disable_web_page_preview=_env_bool("DISABLE_WEB_PAGE_PREVIEW", True),
        pipeline_profile=_normalize_profile(_env_str("PIPELINE_PROFILE", "legacy")),
        naver_max_retries=_env_int("NAVER_MAX_RETRIES", 2),
        naver_backoff_base_sec=_env_float("NAVER_BACKOFF_BASE_SEC", 1.0),
        naver_backoff_max_sec=_env_float("NAVER_BACKOFF_MAX_SEC", 30.0),
        naver_timeout_sec=_env_float("NAVER_TIMEOUT_SEC", 10.0),
        naver_max_requests=_env_int("NAVER_MAX_REQUESTS", 0),
        naver_max_runtime_sec=_env_float("NAVER_MAX_RUNTIME_SEC", 0.0),
        improved_naver_display=_env_int("IMPROVED_NAVER_DISPLAY", 100),
        naver_query_max_results=_env_int("NAVER_QUERY_MAX_RESULTS", 1000),
        send_partial_telegram=_env_bool("SEND_PARTIAL_TELEGRAM", False),
        importance_min_score=_env_int("IMPORTANCE_MIN_SCORE", 65),
        summary_bullet_max_chars=_env_int("SUMMARY_BULLET_MAX_CHARS", 90),
        ai_summary_token_reserve=_env_int("AI_SUMMARY_TOKEN_RESERVE", 8000),
    )


def _normalize_profile(value: str) -> str:
    profile = (value or "legacy").strip().lower()
    if profile not in {"legacy", "improved"}:
        return "legacy"
    return profile


def is_improved(settings: Settings) -> bool:
    return settings.pipeline_profile == "improved"


def results_day_dir(settings: Settings) -> Path:
    return settings.results_dir / settings.search_date
