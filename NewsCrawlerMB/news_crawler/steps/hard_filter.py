from __future__ import annotations

from news_crawler.logger import PipelineLogger
from news_crawler.models import Article, count_active
from news_crawler.settings import Settings
from news_crawler.storage import load_json_config


def hard_filter_articles(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    press_path = settings.config_dir / "press.json"
    noise_path = settings.config_dir / "noise_keyword.json"
    press_dict = load_json_config(press_path)
    noise_keywords = load_json_config(noise_path)

    allowed_domains = set(press_dict.keys())
    input_active = len(articles)
    removed = 0

    logger.step("Step2.HardFilter", "하드필터 시작")

    for article in articles:
        if article.drop:
            continue

        reason = _drop_reason(article, allowed_domains, noise_keywords)
        if reason:
            article.drop = True
            article.drop_reason = reason
            removed += 1

    logger.step_counts(
        "Step2.HardFilter",
        input_active,
        count_active(articles),
        removed_count=removed,
    )
    return articles


def _drop_reason(
    article: Article,
    allowed_domains: set[str],
    noise_keywords: list[str],
) -> str | None:
    if not article.title.strip():
        return "empty_title"
    if not article.link.strip():
        return "empty_link"
    if article.source_domain not in allowed_domains:
        return "press_not_allowed"

    title = article.title
    for kw in noise_keywords:
        if kw and kw in title:
            return f"noise_keyword:{kw}"

    return None
