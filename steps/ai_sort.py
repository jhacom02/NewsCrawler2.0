from __future__ import annotations

from collections import defaultdict

from steps.ai_client import AIBudgetTracker, chat_completion, extract_json_content
from common.logger import PipelineLogger
from common.models import Article, active_articles, count_active
from steps.ai_prompts import AI_SORT_SYSTEM_PROMPT, build_ai_sort_user_prompt
from common.settings import Settings

_VALID_SUITABILITY = frozenset({"high", "medium", "low"})
_NOT_EVALUATED = "not_evaluated"


def _body_for_sort(body: str | None) -> str:
    if body is None:
        return ""
    text = str(body).strip()
    if not text or text == "low quality" or text == "failed" or text.startswith("failed:"):
        return ""
    return text


def sort_articles_by_ai(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
    tracker: AIBudgetTracker,
) -> list[Article]:
    from common.settings import is_improved

    if is_improved(settings):
        from steps.ai_sort_improved import sort_articles_improved

        return sort_articles_improved(articles, settings, logger, tracker)
    input_active = count_active(articles)
    by_category: dict[str, list[Article]] = defaultdict(list)

    for article in active_articles(articles):
        by_category[article.category].append(article)

    logger.step("Step6.AISort", "AI 정렬 시작")

    for category, items in by_category.items():
        items.sort(key=lambda a: a.search_order)
        logger.info(f"  {category} AI 정렬 진행 중 ... ({len(items)}건)")

        if len(items) == 0:
            continue
        if len(items) == 1:
            items[0].ai_rank = 1
            items[0].suitability = _NOT_EVALUATED
            continue

        limited = items[: settings.max_sort_titles_per_category]
        parsed = _sort_category_with_ai(
            category=category,
            items=limited,
            settings=settings,
            logger=logger,
            tracker=tracker,
        )

        if parsed is None:
            logger.info(f"  AI sort fallback: {category}")
            for rank, article in enumerate(items, start=1):
                article.ai_rank = rank
                article.suitability = _NOT_EVALUATED
        else:
            rank_map, suit_map = parsed
            next_rank = max(rank_map.values(), default=0) + 1
            for article in sorted(items, key=lambda a: a.search_order):
                if article.article_id in rank_map:
                    article.ai_rank = rank_map[article.article_id]
                    article.suitability = suit_map.get(
                        article.article_id, _NOT_EVALUATED
                    )
                else:
                    article.ai_rank = next_rank
                    article.suitability = _NOT_EVALUATED
                    next_rank += 1

    logger.info("AI 정렬 완료")
    logger.step_counts("Step6.AISort", input_active, count_active(articles))
    return articles


def _sort_category_with_ai(
    *,
    category: str,
    items: list[Article],
    settings: Settings,
    logger: PipelineLogger,
    tracker: AIBudgetTracker,
) -> tuple[dict[str, int], dict[str, str]] | None:
    payload_items = [
        {
            "article_id": a.article_id,
            "title": a.title[: settings.max_title_chars_for_ai],
            "query": a.query or "",
            "body": _body_for_sort(a.body),
        }
        for a in items
    ]
    budget = max(0, settings.max_ai_input_chars_per_request - len(AI_SORT_SYSTEM_PROMPT))
    user_prompt = build_ai_sort_user_prompt(
        category,
        payload_items,
        max_input_chars=budget,
    )

    content, error = chat_completion(
        settings,
        tracker,
        step="ai_sort",
        system_prompt=AI_SORT_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        max_output_tokens=settings.ai_sort_max_output_tokens,
        category=category,
        article_count=len(items),
    )
    if not content:
        logger.info(f"  AI sort 실패 ({category}): {error}")
        return None

    try:
        parsed = extract_json_content(content)
        rankings = parsed.get("rankings", [])
        for block in rankings:
            if block.get("category") != category:
                continue
            rank_map: dict[str, int] = {}
            suit_map: dict[str, str] = {}
            for row in block.get("items", []):
                article_id = row.get("article_id")
                rank = row.get("rank")
                if not article_id or not isinstance(rank, int):
                    continue
                rank_map[article_id] = rank
                raw_suit = str(row.get("suitability") or "").strip().lower()
                suit_map[article_id] = (
                    raw_suit if raw_suit in _VALID_SUITABILITY else _NOT_EVALUATED
                )
            if rank_map:
                return rank_map, suit_map
        return None
    except (ValueError, TypeError, KeyError) as exc:
        logger.info(f"  AI sort JSON 파싱 실패 ({category}): {exc}")
        return None
