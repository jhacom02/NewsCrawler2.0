"""AI sort: suitability parsing, budget preview shrink, single-article not_evaluated."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from common.models import Article
from common.settings import load_settings
from steps.ai_prompts import AI_SORT_SYSTEM_PROMPT, build_ai_sort_user_prompt
from steps.ai_sort import _body_for_sort, sort_articles_by_ai


def _article(aid: str, *, category: str = "환율", body: str = "본문 " * 50) -> Article:
    return Article(
        article_id=aid,
        date="2026-07-19",
        category=category,
        query="원/달러",
        title=f"title-{aid}",
        press="press",
        source_domain="example.com",
        link=f"https://example.com/{aid}",
        body=body,
        search_order=int(aid.lstrip("A") or 0),
    )


def test_body_for_sort_strips_failed() -> None:
    assert _body_for_sort(None) == ""
    assert _body_for_sort("failed") == ""
    assert _body_for_sort("failed: 접근 차단(403)") == ""
    assert _body_for_sort("low quality") == ""
    assert _body_for_sort("정상 본문") == "정상 본문"


def test_prompt_keeps_all_ids_and_shrinks_preview() -> None:
    items = [
        {
            "article_id": f"A{i}",
            "title": f"title-{i}",
            "query": "q",
            "body": "가" * 800,
        }
        for i in range(5)
    ]
    full = build_ai_sort_user_prompt("환율", items, _preview_chars=400)
    assert all(f"article_id=A{i}" in full for i in range(5))
    tight = build_ai_sort_user_prompt(
        "환율",
        items,
        _preview_chars=400,
        max_input_chars=len(AI_SORT_SYSTEM_PROMPT) + 900,
    )
    assert all(f"article_id=A{i}" in tight for i in range(5))
    assert all(f"title=title-{i}" in tight for i in range(5))
    assert all("query=q" in tight for _ in range(1))
    assert len(tight) <= len(AI_SORT_SYSTEM_PROMPT) + 900 or len(tight) < len(full)


def test_single_article_not_evaluated() -> None:
    settings = load_settings()
    logger = MagicMock()
    tracker = MagicMock()
    articles = [_article("A1")]
    sort_articles_by_ai(articles, settings, logger, tracker)
    assert articles[0].ai_rank == 1
    assert articles[0].suitability == "not_evaluated"


def test_parse_suitability_and_invalid() -> None:
    settings = load_settings()
    logger = MagicMock()
    tracker = MagicMock()
    articles = [_article("A1"), _article("A2"), _article("A3")]
    payload = {
        "rankings": [
            {
                "category": "환율",
                "items": [
                    {"article_id": "A1", "rank": 1, "suitability": "high"},
                    {"article_id": "A2", "rank": 2, "suitability": "weird"},
                    {"article_id": "A3", "rank": 3, "suitability": "low"},
                ],
            }
        ]
    }
    with patch("steps.ai_sort.chat_completion", return_value=('{"x":1}', None)):
        with patch("steps.ai_sort.extract_json_content", return_value=payload):
            sort_articles_by_ai(articles, settings, logger, tracker)
    by_id = {a.article_id: a for a in articles}
    assert by_id["A1"].ai_rank == 1
    assert by_id["A1"].suitability == "high"
    assert by_id["A2"].suitability == "not_evaluated"
    assert by_id["A3"].suitability == "low"


def test_article_from_dict_default_suitability() -> None:
    a = Article.from_dict(
        {
            "article_id": "X",
            "date": "2026-07-19",
            "category": "c",
            "query": "q",
            "title": "t",
            "press": "p",
            "source_domain": "d.com",
            "link": "https://d.com/x",
        }
    )
    assert a.suitability == "not_evaluated"


if __name__ == "__main__":
    test_body_for_sort_strips_failed()
    test_prompt_keeps_all_ids_and_shrinks_preview()
    test_single_article_not_evaluated()
    test_parse_suitability_and_invalid()
    test_article_from_dict_default_suitability()
    print("test_ai_sort: OK")
