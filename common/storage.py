from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from common.io_json import atomic_write_json
from common.logger import PipelineLogger
from common.models import Article
from common.run_context import current_run
from common.settings import Settings, results_day_dir


def ensure_results_dir(settings: Settings) -> Path:
    day_dir = results_day_dir(settings)
    day_dir.mkdir(parents=True, exist_ok=True)
    return day_dir


def _write_targets(settings: Settings, filename: str) -> list[Path]:
    ctx = current_run()
    targets: list[Path] = []
    if ctx is not None:
        targets.append(ctx.run_dir / filename)
        if ctx.promote:
            targets.append(ensure_results_dir(settings) / filename)
        return targets
    return [ensure_results_dir(settings) / filename]


def save_articles(
    articles: list[Article],
    settings: Settings,
    filename: str,
    logger: PipelineLogger,
) -> None:
    payload = [a.to_dict() for a in articles]
    for path in _write_targets(settings, filename):
        try:
            atomic_write_json(path, payload)
            logger.info(f"결과 저장: {path}")
        except OSError as exc:
            logger.error(f"결과 저장 실패 ({filename})", exc)
            raise


def save_json(
    data: Any,
    settings: Settings,
    filename: str,
    logger: PipelineLogger,
) -> None:
    for path in _write_targets(settings, filename):
        try:
            atomic_write_json(path, data)
            logger.info(f"결과 저장: {path}")
        except OSError as exc:
            logger.error(f"결과 저장 실패 ({filename})", exc)
            raise


def load_json_config(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


CHECKPOINT_FILES: dict[int, str] = {
    5: "04_article_text_saved.json",
    6: "05_body_deduped.json",
    7: "06_ai_sorted.json",
    8: "07_scored.json",
    9: "08_bonus_scored.json",
    10: "09_top3_selected.json",
    11: "10_ai_summarized.json",
}


def load_articles(
    settings: Settings,
    filename: str,
    logger: PipelineLogger,
) -> list[Article]:
    path = results_day_dir(settings) / filename
    if not path.exists():
        raise FileNotFoundError(f"체크포인트 파일이 없습니다: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    articles = [Article.from_dict(item) for item in data]
    logger.info(f"체크포인트 로드: {path} ({len(articles)}건)")
    return articles
