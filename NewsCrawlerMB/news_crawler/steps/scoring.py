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
    """카테고리별 AI 순위를 1~100 퍼센타일 base_score로 부여한다."""
    input_active = count_active(articles)
    by_category: dict[str, list[Article]] = defaultdict(list)

    for article in active_articles(articles):
        by_category[article.category].append(article)

    for category, items in by_category.items():
        items.sort(
            key=lambda a: (
                a.ai_rank if a.ai_rank is not None else 10**9,
                a.search_order,
            )
        )
        count = len(items)
        for idx, article in enumerate(items):
            # idx=0 (최상위) → ~100, 동점은 이후 ai_rank/search_order로 해소
            article.base_score = max(1, round(100 * (count - idx) / count))

    logger.info("기본 점수 부여 완료 (퍼센타일 1~100)")
    logger.step_counts("Step7.BaseScore", input_active, count_active(articles))
    return articles


def apply_bonus_and_resort(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    """priority_press(1~5) × weight를 bonus로 합산 후 재정렬한다."""
    priority_path = settings.config_dir / "priority_press.json"
    priority_press = load_json_config(priority_path)
    weight = settings.priority_press_bonus_weight
    input_active = count_active(articles)

    for article in active_articles(articles):
        priority = int(priority_press.get(article.source_domain, 0))
        article.bonus_score = priority * weight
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

    logger.info(
        f"추가 점수 합산 및 재정렬 완료 "
        f"(PRIORITY_PRESS_BONUS_WEIGHT={weight}, 예: priority5→bonus{5 * weight})"
    )
    logger.step_counts("Step8.BonusScore", input_active, count_active(articles))
    return articles
