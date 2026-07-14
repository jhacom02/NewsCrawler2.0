from __future__ import annotations

from collections import defaultdict

from news_crawler.logger import PipelineLogger
from news_crawler.models import Article, active_articles, count_active
from news_crawler.settings import Settings
from news_crawler.storage import load_json_config


def assign_base_scores(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    input_active = count_active(articles)
    by_category: dict[str, list[Article]] = defaultdict(list)

    for article in active_articles(articles):
        by_category[article.category].append(article)

    for category, items in by_category.items():
        items.sort(key=lambda a: (a.ai_rank if a.ai_rank is not None else 10**9, a.search_order))
        count = len(items)
        for idx, article in enumerate(items):
            article.base_score = max(1, count - idx)

    logger.info("기본 점수 부여 완료")
    logger.step_counts("Step7.BaseScore", input_active, count_active(articles))
    return articles


def apply_bonus_and_resort(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    priority_path = settings.config_dir / "priority_press.json"
    priority_press = load_json_config(priority_path)
    input_active = count_active(articles)

    for article in active_articles(articles):
        article.bonus_score = int(priority_press.get(article.source_domain, 0))
        article.final_score = int((article.base_score or 0) + (article.bonus_score or 0))

    active = active_articles(articles)
    active.sort(
        key=lambda a: (
            -(a.final_score or 0),
            -(a.bonus_score or 0),
            a.ai_rank if a.ai_rank is not None else 10**9,
            a.search_order,
        )
    )

    logger.info("추가 점수 합산 및 재정렬 완료")
    logger.step_counts("Step8.BonusScore", input_active, count_active(articles))
    return articles
