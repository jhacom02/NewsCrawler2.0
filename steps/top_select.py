from __future__ import annotations

from collections import defaultdict

from common.logger import PipelineLogger
from common.models import Article, active_articles
from common.priority import load_priority_press, priority_score
from common.settings import Settings, is_improved


def select_top_per_category(
    articles: list[Article],
    category_order: list[str],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    if is_improved(settings):
        return _select_improved(articles, category_order, settings, logger)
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


def _reject_reason(article: Article, settings: Settings, category_order: list[str]) -> str | None:
    if article.evaluation_status != "evaluated":
        return article.evaluation_status or "not_evaluated"
    primary = article.primary_category or ""
    if primary not in category_order:
        return "unclassified"
    if (article.suitability or "").strip().lower() not in {"high", "medium"}:
        return "suitability"
    if int(article.importance_score or 0) < settings.importance_min_score:
        return "below_importance"
    if article.body_status not in {"full", "partial"}:
        return "body_unavailable"
    return None


def _select_improved(
    articles: list[Article],
    category_order: list[str],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    priority = load_priority_press(settings)
    eligible: list[Article] = []
    for article in articles:
        if article.drop:
            article.rejection_reason = article.rejection_reason or "filtered"
            continue
        reason = _reject_reason(article, settings, category_order)
        if reason:
            article.rejection_reason = reason
            continue
        eligible.append(article)
    eligible.sort(
        key=lambda article: (
            -(article.importance_score or 0),
            -priority_score(article, priority),
            article.search_order,
        )
    )
    selected: list[Article] = []
    counts: dict[str, int] = defaultdict(int)
    seen: set[str] = set()
    for article in eligible:
        identity = article.article_key or article.canonical_url or article.link
        if identity in seen:
            article.rejection_reason = "duplicate_article"
            continue
        category = article.primary_category
        if counts[category] >= settings.category_top_n:
            article.rejection_reason = "category_cap"
            continue
        if len(selected) >= settings.max_summary_articles:
            article.rejection_reason = "global_cap"
            continue
        article.selection_reason = "importance"
        article.rejection_reason = ""
        selected.append(article)
        counts[category] += 1
        seen.add(identity)
    logger.step_counts(
        "Step9.TopSelect",
        count_active_input(articles),
        len(selected),
        extra=f"improved 최소 {settings.importance_min_score}점, 최대 {settings.max_summary_articles}건",
    )
    return selected


def count_active_input(articles: list[Article]) -> int:
    return sum(1 for a in articles if not a.drop)
