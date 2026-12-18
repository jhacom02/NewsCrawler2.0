from __future__ import annotations

from collections import defaultdict

from common.logger import PipelineLogger
from common.models import Article, active_articles, count_active
from common.priority import load_priority_press
from common.settings import Settings, is_improved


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
        items.sort(
            key=lambda a: (
                a.ai_rank if a.ai_rank is not None else 10**9,
                a.search_order,
            )
        )
        count = len(items)
        for idx, article in enumerate(items):
            article.base_score = max(1, round(100 * (count - idx) / count))

    logger.info("기본 점수 부여 완료 (퍼센타일 1~100)")
    logger.step_counts("Step7.BaseScore", input_active, count_active(articles))
    return articles


def apply_bonus_and_resort(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    priority_press = load_priority_press(settings)
    weight = settings.priority_press_bonus_weight
    input_active = count_active(articles)

    for article in active_articles(articles):
        priority = int(priority_press.get(article.source_domain, 0))
        article.bonus_score = priority * weight
        if is_improved(settings) and article.evaluation_status == "evaluated":
            article.final_score = int(article.importance_score or 0)
        elif is_improved(settings):
            article.final_score = 0
        else:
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
        f"(PRIORITY_PRESS_BONUS_WEIGHT={weight}, 예: priority10→bonus{10 * weight})"
    )
    logger.step_counts("Step8.BonusScore", input_active, count_active(articles))
    return articles
