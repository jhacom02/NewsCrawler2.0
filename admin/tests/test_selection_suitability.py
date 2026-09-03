"""selection_review merge + KPI threshold uses full scored candidates."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from admin.admin import _kpi_from_reviews
from admin.eval.selection_review import build_selection_review
from common.models import Article


def _a(
    aid: str,
    *,
    category: str = "환율",
    suitability: str = "high",
    final_score: int = 100,
    ai_rank: int = 1,
    search_order: int = 0,
) -> Article:
    return Article(
        article_id=aid,
        date="2026-07-19",
        category=category,
        query="q",
        title=f"t-{aid}",
        press="p",
        source_domain="example.com",
        link=f"https://example.com/{aid}",
        suitability=suitability,
        final_score=final_score,
        bonus_score=0,
        base_score=final_score,
        ai_rank=ai_rank,
        search_order=search_order,
    )


def test_merge_preserves_human_suitability() -> None:
    scored = [
        _a("A1", final_score=130, ai_rank=1),
        _a("A2", final_score=120, ai_rank=2, suitability="medium"),
        _a("A3", final_score=110, ai_rank=3, suitability="low"),
        _a("A4", final_score=100, ai_rank=4, suitability="high"),
    ]
    selected = scored[:3]
    previous = {
        "date": "2026-07-19",
        "categories": [
            {
                "category": "환율",
                "selected": [
                    {
                        "article_id": "A1",
                        "human_label": "important",
                        "human_suitability": "high",
                    }
                ],
                "near_miss": [
                    {
                        "article_id": "A4",
                        "human_label": "not_important",
                        "human_suitability": "medium",
                    }
                ],
            }
        ],
    }
    review = build_selection_review(
        date="2026-07-19",
        scored_articles=scored,
        selected_articles=selected,
        category_order=["환율"],
        top_n=3,
        previous=previous,
    )
    cat = review["categories"][0]
    a1 = next(r for r in cat["selected"] if r["article_id"] == "A1")
    assert a1["human_label"] == "important"
    assert a1["human_suitability"] == "high"
    assert a1["suitability"] == "high"
    assert "base_score" in a1
    assert "memo" not in a1
    a4 = next(r for r in cat["near_miss"] if r["article_id"] == "A4")
    assert a4["human_suitability"] == "medium"


def test_threshold_uses_full_scored_not_just_review() -> None:
    # 15 candidates, 5 high — review only shows 2 high in top6 would undercount
    scored = []
    for i in range(15):
        suit = "high" if i < 5 else "low"
        scored.append(
            _a(
                f"A{i}",
                suitability=suit,
                final_score=200 - i,
                ai_rank=i + 1,
                search_order=i,
            )
        )
    selected = scored[:3]
    review = build_selection_review(
        date="2026-07-19",
        scored_articles=scored,
        selected_articles=selected,
        category_order=["환율"],
        top_n=3,
    )
    # label a couple
    review["categories"][0]["selected"][0]["human_label"] = "important"
    review["categories"][0]["selected"][0]["human_suitability"] = "high"

    kpi = _kpi_from_reviews(None, review, scored=scored, live_top=selected)
    th = kpi["selection_threshold"]
    assert th["available"] is True
    assert th["suitability_distribution"]["high"] == 5
    assert th["suitability_distribution"]["low"] == 10
    high_only = th["thresholds"]["high_only"]
    # one category, 5 high → strict return min(3,5)=3, not empty
    assert high_only["strict_avg_return"] == 3.0
    assert high_only["strict_empty_category_rate"] == 0.0


def test_suitability_coverage_and_matrix() -> None:
    scored = [
        _a("A1", final_score=130, ai_rank=1, suitability="high"),
        _a("A2", final_score=120, ai_rank=2, suitability="medium"),
        _a("A3", final_score=110, ai_rank=3, suitability="low"),
        _a("A4", final_score=100, ai_rank=4, suitability="high"),
        _a("A5", final_score=90, ai_rank=5, suitability="medium"),
        _a("A6", final_score=80, ai_rank=6, suitability="low"),
        _a("A7", final_score=70, ai_rank=7, suitability="high"),
        _a("A8", final_score=60, ai_rank=8, suitability="medium"),
        _a("A9", final_score=50, ai_rank=9, suitability="low"),
    ]
    selected = scored[:3]
    review = build_selection_review(
        date="2026-07-19",
        scored_articles=scored,
        selected_articles=selected,
        category_order=["환율"],
        top_n=3,
    )
    # near-miss capped at 6
    assert len(review["categories"][0]["near_miss"]) == 6

    cat = review["categories"][0]
    cat["selected"][0]["human_suitability"] = "high"  # match
    cat["selected"][1]["human_suitability"] = "high"  # AI medium ≠ human high
    cat["selected"][2]["human_suitability"] = "low"  # match
    cat["near_miss"][0]["human_suitability"] = "high"  # AI high match
    # rest unlabeled

    kpi = _kpi_from_reviews(None, review, scored=scored, live_top=selected)
    th = kpi["selection_threshold"]
    cov = th["human_suitability_coverage"]
    assert cov["total"] == 9  # 3 selected + 6 near_miss
    assert cov["labeled"] == 4

    agree = th["ai_human_suitability_agreement"]
    assert agree["n"] == 4
    assert agree["matches"] == 3  # A1, A3, near_miss[0]
    assert agree["rate"] is None  # n < _MIN_RATE_N (5)

    mx = th["ai_human_suitability_matrix"]
    assert mx["high"]["high"] == 2  # A1 + near_miss A4
    assert mx["medium"]["high"] == 1  # A2
    assert mx["low"]["low"] == 1  # A3
    assert sum(mx[ai][h] for ai in mx for h in mx[ai]) == agree["n"]


if __name__ == "__main__":
    test_merge_preserves_human_suitability()
    test_threshold_uses_full_scored_not_just_review()
    test_suitability_coverage_and_matrix()
    print("test_selection_suitability: OK")
