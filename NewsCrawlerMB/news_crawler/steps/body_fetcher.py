from __future__ import annotations

import re
import time

import requests
import trafilatura

from news_crawler.logger import PipelineLogger
from news_crawler.models import Article, count_active
from news_crawler.settings import Settings


def _normalize_body(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _fetch_body(link: str, settings: Settings) -> str | None:
    try:
        response = requests.get(
            link,
            timeout=settings.openai_timeout,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        )
        response.raise_for_status()
        extracted = trafilatura.extract(
            response.text,
            include_comments=False,
            include_tables=False,
        )
        if not extracted:
            return None
        return _normalize_body(extracted)
    except (requests.RequestException, ValueError):
        return None


def fetch_article_bodies(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    input_active = count_active(articles)
    success = 0
    failed = 0
    low_quality = 0

    targets = [a for a in articles if not a.drop]
    logger.step("Step4.BodyFetch", f"원문 추출 시작 ({len(targets)}건)")

    for i, article in enumerate(targets, 1):
        if i % 10 == 0 or i == len(targets):
            logger.info(f"  원문 추출 진행 {i}/{len(targets)}")

        body = _fetch_body(article.link, settings)
        if body is None:
            article.body = "failed"
            failed += 1
        elif len(body) < settings.min_body_length_for_dedupe:
            article.body = "low quality"
            low_quality += 1
        else:
            article.body = body
            success += 1

        if i < len(targets):
            time.sleep(settings.request_delay)

    logger.step_counts(
        "Step4.BodyFetch",
        input_active,
        count_active(articles),
        extra=f"성공 {success}건, 실패 {failed}건, 저품질 {low_quality}건",
    )
    return articles
