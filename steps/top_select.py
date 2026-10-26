from __future__ import annotations

from collections import defaultdict

from common.logger import PipelineLogger
from common.models import Article, active_articles
from common.settings import Settings


def select_top_per_category(
    articles: list[Article],
    category_order: list[str],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    by_category: dict[str, list[Article]] = defaultdict(list)
    for article in active_articles(articles):
        by_category[article.category].append(article)

    selected: list[Article] = []
    for category in category_order:
        items = [
            a
            for a in by_category.get(category, [])
            if (a.suitability or "").strip().lower() != "low"
        ]
        items.sort(
            key=lambda a: (
                -(a.final_score or 0),
                -(a.bonus_score or 0),
                a.ai_rank if a.ai_rank is not None else 10**9,
                a.search_order,
            )
        )
        top_n = items[: settings.category_top_n]
        selected.extend(top_n)
        logger.info(f"  [{category}] Top{settings.category_top_n} → {len(top_n)}건")

    if len(selected) > settings.max_summary_articles:
        selected = selected[: settings.max_summary_articles]

    logger.step_counts(
        "Step9.TopSelect",
        count_active_input(articles),
        len(selected),
        extra=f"최대 {settings.max_summary_articles}건",
    )
    return selected


def count_active_input(articles: list[Article]) -> int:
    return sum(1 for a in articles if not a.drop)
