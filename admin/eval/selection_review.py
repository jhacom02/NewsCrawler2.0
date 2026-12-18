from __future__ import annotations

from collections import defaultdict
from typing import Any

from common.models import Article, active_articles

_NEAR_MISS_N = 6
_PREVIEW_CHARS = 400

_LEGACY_LABELS = {
    "must_read": "important",
    "ok": "important",
    "missed": "important",
    "skip": "not_important",
}


def _preview(text: str | None) -> str:
    if not text:
        return ""
    text = text.strip()
    if len(text) <= _PREVIEW_CHARS:
        return text
    return text[:_PREVIEW_CHARS] + "..."


def normalize_selection_label(label: str) -> str:
    label = (label or "").strip()
    return _LEGACY_LABELS.get(label, label)


def _article_row(article: Article) -> dict[str, Any]:
    return {
        "article_id": article.article_id,
        "category": article.category,
        "title": article.title,
        "press": article.press,
        "link": article.link,
        "date": article.date,
        "base_score": article.base_score,
        "final_score": article.final_score,
        "bonus_score": article.bonus_score,
        "ai_rank": article.ai_rank,
        "suitability": article.suitability or "not_evaluated",
        "search_order": article.search_order,
        "body_preview": _preview(article.body),
        "human_label": "",
        "human_suitability": "",
        "canonical_url": article.canonical_url,
        "article_key": article.article_key,
        "importance_score": article.importance_score,
        "primary_category": article.primary_category,
        "rejection_reason": article.rejection_reason,
    }


def _sort_key(article: Article) -> tuple:
    return (
        -(article.final_score or 0),
        -(article.bonus_score or 0),
        article.ai_rank if article.ai_rank is not None else 10**9,
        article.search_order,
    )


def _row_key(category: str, kind: str, article_id: str) -> tuple[str, str, str]:
    return (category, kind, article_id)


def _merge_labels(
    categories: list[dict[str, Any]],
    previous: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    if not previous:
        return categories
    labels: dict[tuple[str, str, str], dict[str, str]] = {}
    for cat in previous.get("categories") or []:
        name = str(cat.get("category") or "")
        for kind in ("selected", "near_miss"):
            for row in cat.get(kind) or []:
                raw_label = str(row.get("human_label") or "")
                saved_row = {
                    "human_label": normalize_selection_label(raw_label),
                    "human_suitability": str(row.get("human_suitability") or "").strip(),
                    "legacy_human_label": raw_label if raw_label != normalize_selection_label(raw_label) else "",
                    "human_alt_category": str(row.get("human_alt_category") or ""),
                    "human_new_info": str(row.get("human_new_info") or ""),
                    "human_duplicate": str(row.get("human_duplicate") or ""),
                    "human_summary_quality": str(row.get("human_summary_quality") or ""),
                    "human_number_missing": str(row.get("human_number_missing") or ""),
                    "human_fact_error": str(row.get("human_fact_error") or ""),
                    "human_memo": str(row.get("human_memo") or ""),
                }
                labels[_row_key(name, kind, str(row.get("article_id") or ""))] = saved_row
                url = str(row.get("canonical_url") or "")
                if url:
                    labels[_row_key(name, kind, "url:" + url)] = saved_row
    for cat in categories:
        name = str(cat.get("category") or "")
        for kind in ("selected", "near_miss"):
            for row in cat.get(kind) or []:
                saved = labels.get(_row_key(name, kind, str(row.get("article_id") or "")))
                if not saved and row.get("canonical_url"):
                    saved = labels.get(_row_key(name, kind, "url:" + str(row.get("canonical_url"))))
                if saved:
                    row["human_label"] = saved["human_label"]
                    row["human_suitability"] = saved["human_suitability"]
                    for key in (
                        "legacy_human_label",
                        "human_alt_category",
                        "human_new_info",
                        "human_duplicate",
                        "human_summary_quality",
                        "human_number_missing",
                        "human_fact_error",
                        "human_memo",
                    ):
                        if saved.get(key):
                            row[key] = saved[key]
    return categories


def _review_pools(articles: list[Article]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for article in articles:
        reason = article.rejection_reason or ""
        status = article.evaluation_status or ""
        body_status = article.body_status or ""
        if not reason and status not in {"not_evaluated", "evaluation_failed"} and body_status not in {
            "failed",
            "blocked",
            "snippet_only",
        }:
            continue
        rows.append(
            {
                "article_id": article.article_id,
                "title": article.title,
                "category": article.primary_category or article.category,
                "reason": reason or status or body_status,
                "canonical_url": article.canonical_url,
                "body_status": body_status,
            }
        )
        if len(rows) >= 40:
            break
    return rows


def build_selection_review(
    *,
    date: str,
    scored_articles: list[Article],
    selected_articles: list[Article],
    category_order: list[str],
    top_n: int = 3,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    selected_ids = {a.article_id for a in selected_articles}
    by_category: dict[str, list[Article]] = defaultdict(list)
    for article in active_articles(scored_articles):
        by_category[article.category].append(article)

    categories: list[dict[str, Any]] = []
    for category in category_order:
        items = sorted(by_category.get(category, []), key=_sort_key)
        selected_rows = [
            _article_row(a) for a in items if a.article_id in selected_ids
        ][:top_n]
        order = {
            a.article_id: i
            for i, a in enumerate(selected_articles)
            if a.category == category
        }
        selected_rows.sort(key=lambda r: order.get(r["article_id"], 10**9))

        near_miss_rows: list[dict[str, Any]] = []
        for article in items:
            if article.article_id in selected_ids:
                continue
            near_miss_rows.append(_article_row(article))
            if len(near_miss_rows) >= _NEAR_MISS_N:
                break

        categories.append(
            {
                "category": category,
                "selected": selected_rows,
                "near_miss": near_miss_rows,
            }
        )

    categories = _merge_labels(categories, previous)
    return {
        "date": date,
        "categories": categories,
        "review_pools": _review_pools(scored_articles),
    }
