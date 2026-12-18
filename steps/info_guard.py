from __future__ import annotations

from collections import defaultdict

from common.models import Article
from common.numbers import material_numbers
from common.priority import load_priority_press, priority_score
from common.settings import Settings, is_improved
from steps.body_dedupe import normalize_body_for_dedupe
from steps.body_text import normalize_body_shadow, usable_body


def pick_shadow_representative(
    articles: list[Article],
    priority_press: dict[str, int],
    body_snapshot: dict[str, str | None] | None = None,
) -> Article:
    def key(item: Article) -> tuple:
        if body_snapshot is None:
            text = item.body or ""
        else:
            text = str(body_snapshot.get(item.article_id) or "")
        return (
            usable_body(item.body_status) or bool(text),
            priority_score(item, priority_press),
            item.date or "",
        )

    return max(articles, key=key)


def annotate_dedupe_policy(
    articles: list[Article],
    settings: Settings,
    body_snapshot: dict[str, str | None],
) -> dict:
    """알고리즘 drop은 바꾸지 않는다. improved에서만 Shadow 메모를 남긴다."""
    if not is_improved(settings):
        return {"applied": False, "info_guard_candidates": 0, "normalization_deltas": 0}
    priority = load_priority_press(settings)
    by_id = {article.article_id: article for article in articles}
    guard_count = 0
    for article in articles:
        if not article.drop or not article.duplicate_of:
            continue
        representative = by_id.get(article.duplicate_of)
        if representative is None:
            continue
        article.dedupe_group_id = article.duplicate_of
        article.dedupe_edge_similarity = article.body_tfidf_score
        left = material_numbers(_text(article, body_snapshot))
        right = material_numbers(_text(representative, body_snapshot))
        extra = sorted(left - right)
        if extra:
            article.info_guard_candidate = True
            article.info_guard_evidence = ", ".join(extra[:8])
            article.dedupe_policy = "shadow_info_guard"
            guard_count += 1
        else:
            article.dedupe_policy = "algorithm_drop"

    groups: dict[str, list[Article]] = defaultdict(list)
    for article in articles:
        root = article.duplicate_of or article.article_id
        if article.drop or article.duplicate_of:
            groups[root].append(article)
            groups[root]
        if not article.drop:
            groups[article.article_id].append(article)
    shadow_changes = 0
    for root, members in groups.items():
        unique = {item.article_id: item for item in members}
        if len(unique) < 2 or root not in by_id:
            continue
        chosen = pick_shadow_representative(
            list(unique.values()),
            priority,
            body_snapshot,
        )
        if chosen.article_id != root:
            by_id[root].dedupe_policy = f"shadow_representative:{chosen.article_id}"
            shadow_changes += 1
        for item in unique.values():
            item.dedupe_group_id = item.dedupe_group_id or root

    deltas = 0
    for article in articles:
        raw = body_snapshot.get(article.article_id) or ""
        if not raw or raw.startswith("failed"):
            continue
        legacy = normalize_body_for_dedupe(raw)
        shadow = normalize_body_shadow(raw)
        if len(shadow) > len(legacy) + 20:
            deltas += 1
    return {
        "applied": False,
        "mode": "shadow",
        "info_guard_candidates": guard_count,
        "shadow_representative_changes": shadow_changes,
        "normalization_deltas": deltas,
    }


def _snapshot_text(article: Article, body_snapshot: dict[str, str | None]) -> str:
    return str(body_snapshot.get(article.article_id) or "")


def _text(article: Article, body_snapshot: dict[str, str | None]) -> str:
    return f"{article.title}\n{_snapshot_text(article, body_snapshot)}"
