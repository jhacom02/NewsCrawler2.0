from __future__ import annotations

import re
from collections import defaultdict

from common.logger import PipelineLogger
from common.models import Article, active_articles, count_active
from common.settings import Settings
from steps.ai_client import AIBudgetTracker, chat_completion, extract_json_content
from steps.ai_prompts_improved import (
    AI_SORT_SYSTEM_PROMPT_IMPROVED,
    build_improved_sort_user_prompt,
)
from steps.body_text import clean_body_for_ai

CATEGORIES = ("금리", "크레딧", "외환", "원자재", "대체자산", "한국 매크로", "금융권 AI")
_SUITABILITY = frozenset({"high", "medium", "low"})
_SCORE_MAX = {
    "impact": 30,
    "persistence": 25,
    "novelty": 20,
    "practical": 15,
    "evidence": 10,
}
_VERSION = "improved-sort-1"
_NUMBER_SENTENCE = re.compile(r"[^.!?\n]*\d[^.!?\n]*")


def sort_articles_improved(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
    tracker: AIBudgetTracker,
) -> list[Article]:
    logger.step("Step6.AISort", "improved 절대평가 시작")
    pending = [article for article in active_articles(articles) if article.body_status != "blocked"]
    for article in active_articles(articles):
        if article.body_status == "blocked":
            _mark_unevaluated(article, "body_blocked")
    batches = _batches(pending, settings)
    for batch in batches:
        _evaluate_batch(batch, settings, logger, tracker)
    _assign_ranks(articles)
    logger.step_counts("Step6.AISort", count_active(articles), count_active(articles))
    return articles


def _batches(items: list[Article], settings: Settings) -> list[list[Article]]:
    batches: list[list[Article]] = []
    current: list[Article] = []
    current_chars = 0
    budget = max(1000, settings.max_ai_input_chars_per_request - len(AI_SORT_SYSTEM_PROMPT_IMPROVED))
    for article in items:
        preview = _preview(article, settings)
        cost = len(preview) + len(article.title) + 80
        if current and current_chars + cost > budget:
            batches.append(current)
            current = []
            current_chars = 0
        current.append(article)
        current_chars += cost
    if current:
        batches.append(current)
    return batches


def _preview(article: Article, settings: Settings) -> str:
    source = article.clean_body or clean_body_for_ai(article.body or "")
    if article.body_status in {"failed", "blocked", "snippet_only"} or not source:
        source = article.search_description or ""
    head = source[: settings.max_body_chars_for_ai]
    tail_bits = _NUMBER_SENTENCE.findall(source[len(head) : len(head) + 2000])
    extra = " ".join(bit.strip() for bit in tail_bits[:3])
    return (head + " " + extra).strip()


def _evaluate_batch(
    batch: list[Article],
    settings: Settings,
    logger: PipelineLogger,
    tracker: AIBudgetTracker,
) -> None:
    estimated = 800 + 120 * len(batch)
    if not tracker.can_reserve(estimated, settings.ai_summary_token_reserve):
        for article in batch:
            _mark_unevaluated(article, "budget")
        logger.info(f"  AI sort 예산 부족 {len(batch)}건")
        return
    parsed = _call(batch, settings, logger, tracker)
    if parsed is None and tracker.can_reserve(estimated, settings.ai_summary_token_reserve):
        parsed = _call(batch, settings, logger, tracker)
    if parsed is None:
        for article in batch:
            _mark_failed(article, "evaluation_failed")
        return
    for article in batch:
        row = parsed.get(article.article_id)
        if row is None:
            _mark_failed(article, "missing_id")
            continue
        _apply_row(article, row)


def _call(
    batch: list[Article],
    settings: Settings,
    logger: PipelineLogger,
    tracker: AIBudgetTracker,
) -> dict[str, dict] | None:
    payload = []
    for article in batch:
        payload.append(
            {
                "article_id": article.article_id,
                "title": article.title,
                "published_at": article.published_at or article.date,
                "source_category": article.source_category or article.category,
                "matched_queries": article.matched_queries or [article.query],
                "matched_categories": article.matched_categories or [article.category],
                "body_status": article.body_status,
                "body": _preview(article, settings)[: settings.max_body_chars_for_ai],
            }
        )
    user_prompt = build_improved_sort_user_prompt(
        payload,
        max_chars=settings.max_ai_input_chars_per_request,
    )
    content, error = chat_completion(
        settings,
        tracker,
        step="ai_sort",
        system_prompt=AI_SORT_SYSTEM_PROMPT_IMPROVED,
        user_prompt=user_prompt,
        max_output_tokens=settings.ai_sort_max_output_tokens,
        category="mixed",
        article_count=len(batch),
    )
    if not content:
        logger.info(f"  improved AI sort 실패: {error}")
        return None
    try:
        parsed = extract_json_content(content)
    except (ValueError, TypeError):
        return None
    return _validate(parsed, [article.article_id for article in batch])


def _validate(parsed: dict, expected_ids: list[str]) -> dict[str, dict] | None:
    rows = parsed.get("items") if isinstance(parsed, dict) else None
    if not isinstance(rows, list):
        return None
    found: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            return None
        article_id = str(row.get("article_id") or "")
        if article_id not in expected_ids or article_id in found:
            return None
        category = str(row.get("primary_category") or "")
        if category not in CATEGORIES and category not in {"unclassified", "review_required"}:
            return None
        suitability = str(row.get("suitability") or "").lower()
        if suitability not in _SUITABILITY:
            return None
        scores = row.get("scores")
        if not isinstance(scores, dict):
            return None
        for name, limit in _SCORE_MAX.items():
            value = scores.get(name)
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= limit:
                return None
        found[article_id] = row
    if set(found) != set(expected_ids):
        return None
    return found


def _apply_row(article: Article, row: dict) -> None:
    scores = row["scores"]
    article.impact_score = scores["impact"]
    article.persistence_score = scores["persistence"]
    article.novelty_score = scores["novelty"]
    article.practical_score = scores["practical"]
    article.evidence_score = scores["evidence"]
    article.importance_score = (
        scores["impact"]
        + scores["persistence"]
        + scores["novelty"]
        + scores["practical"]
        + scores["evidence"]
    )
    article.primary_category = str(row.get("primary_category") or "")
    article.secondary_categories = [str(item) for item in row.get("secondary_categories") or []]
    article.suitability = str(row.get("suitability") or "").lower()
    article.event_type = str(row.get("event_type") or "")
    article.affected_markets = [str(item) for item in row.get("affected_markets") or []]
    article.time_horizon = str(row.get("time_horizon") or "")
    article.business_tags = [str(item) for item in row.get("business_tags") or []]
    article.evaluation_reason = str(row.get("evaluation_reason") or "")
    article.evaluation_status = "evaluated"
    article.evaluation_version = _VERSION
    article.input_evidence_type = article.body_status or "title_only"


def _assign_ranks(articles: list[Article]) -> None:
    grouped: dict[str, list[Article]] = defaultdict(list)
    for article in articles:
        if article.evaluation_status == "evaluated":
            grouped[article.primary_category or article.category].append(article)
    for items in grouped.values():
        items.sort(key=lambda article: (-(article.importance_score or 0), article.search_order))
        for rank, article in enumerate(items, start=1):
            article.ai_rank = rank


def _mark_unevaluated(article: Article, reason: str) -> None:
    article.suitability = "not_evaluated"
    article.evaluation_status = "not_evaluated"
    article.evaluation_reason = reason
    article.importance_score = None
    article.ai_rank = None


def _mark_failed(article: Article, reason: str) -> None:
    article.suitability = "not_evaluated"
    article.evaluation_status = "evaluation_failed"
    article.evaluation_reason = reason
    article.importance_score = None
    article.ai_rank = None
