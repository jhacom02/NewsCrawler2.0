from __future__ import annotations

from typing import Any

from common.models import Article

_PREVIEW_CHARS = 400
_MAX_TFIDF = 80
_MAX_EXACT = 20
_MAX_SHADOW_ONLY = 50

_DEDUPE_REASONS = frozenset({"body_tfidf_duplicate", "body_exact_duplicate"})


def _preview(text: str | None) -> str:
    if not text:
        return ""
    text = text.strip()
    if len(text) <= _PREVIEW_CHARS:
        return text
    return text[:_PREVIEW_CHARS] + "..."


def _side(
    article: Article | None,
    *,
    body_by_id: dict[str, Article] | None = None,
) -> dict[str, Any]:
    if article is None:
        return {
            "article_id": "",
            "category": "",
            "title": "",
            "press": "",
            "link": "",
            "date": "",
            "body_preview": "",
        }
    body_src = article
    if body_by_id and article.article_id in body_by_id:
        body_src = body_by_id[article.article_id]
    return {
        "article_id": article.article_id,
        "category": article.category,
        "title": article.title,
        "press": article.press,
        "link": article.link,
        "date": article.date,
        "body_preview": _preview(body_src.body),
    }


def _item_key(item: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(item.get("source") or ""),
        str((item.get("candidate") or {}).get("article_id") or ""),
        str((item.get("representative") or {}).get("article_id") or ""),
    )


def _merge_labels(
    items: list[dict[str, Any]],
    previous: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    if not previous:
        return items
    labels: dict[tuple[str, str, str], dict[str, str]] = {}
    for old in previous.get("items") or []:
        labels[_item_key(old)] = {
            "human_label": str(old.get("human_label") or ""),
            "memo": str(old.get("memo") or ""),
        }
    for item in items:
        saved = labels.get(_item_key(item))
        if saved:
            item["human_label"] = saved["human_label"]
            item["memo"] = saved["memo"]
    return items


def _make_pair(
    *,
    source: str,
    candidate: Article,
    representative: Article | None,
    drop_reason: str | None,
    score: float | None,
    body_by_id: dict[str, Article] | None,
) -> dict[str, Any]:
    return {
        "source": source,
        "body_tfidf_score": score,
        "drop_reason": drop_reason or "",
        "candidate": _side(candidate, body_by_id=body_by_id),
        "representative": _side(representative, body_by_id=body_by_id),
        "human_label": "",
        "memo": "",
    }


def build_dedupe_review(
    *,
    date: str,
    live_articles: list[Article],
    shadow_articles: list[Article] | None = None,
    body_articles: list[Article] | None = None,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build dedupe_review.json from live drops (+ optional shadow-only)."""
    by_id_live = {a.article_id: a for a in live_articles}
    body_by_id = {a.article_id: a for a in (body_articles or live_articles)}

    live_tfidf: list[dict[str, Any]] = []
    live_exact: list[dict[str, Any]] = []
    live_drop_ids: set[str] = set()

    for article in live_articles:
        if not article.drop or article.drop_reason not in _DEDUPE_REASONS:
            continue
        live_drop_ids.add(article.article_id)
        rep = by_id_live.get(article.duplicate_of or "")
        pair = _make_pair(
            source="live_drop",
            candidate=article,
            representative=rep,
            drop_reason=article.drop_reason,
            score=article.body_tfidf_score,
            body_by_id=body_by_id,
        )
        if article.drop_reason == "body_exact_duplicate":
            live_exact.append(pair)
        else:
            live_tfidf.append(pair)

    live_tfidf.sort(key=lambda p: -(p.get("body_tfidf_score") or 0))
    live_exact.sort(key=lambda p: p["candidate"]["article_id"])

    items = live_tfidf[:_MAX_TFIDF] + live_exact[:_MAX_EXACT]

    if shadow_articles:
        by_id_shadow = {a.article_id: a for a in shadow_articles}
        shadow_only: list[dict[str, Any]] = []
        for article in shadow_articles:
            if not article.drop_candidate:
                continue
            if article.drop_reason_candidate not in _DEDUPE_REASONS:
                continue
            if article.article_id in live_drop_ids:
                continue
            rep = by_id_shadow.get(article.duplicate_of_candidate or "")
            shadow_only.append(
                _make_pair(
                    source="shadow_only",
                    candidate=article,
                    representative=rep,
                    drop_reason=article.drop_reason_candidate,
                    score=article.body_tfidf_score,
                    body_by_id=body_by_id,
                )
            )
        shadow_only.sort(key=lambda p: -(p.get("body_tfidf_score") or 0))
        items.extend(shadow_only[:_MAX_SHADOW_ONLY])

    items = _merge_labels(items, previous)
    return {"date": date, "items": items}
