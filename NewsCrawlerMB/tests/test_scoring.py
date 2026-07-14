"""Step7/8 scoring: percentile base + weighted priority press."""

from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from news_crawler.logger import PipelineLogger
from news_crawler.models import Article
from news_crawler.settings import load_settings
from news_crawler.steps.scoring import apply_bonus_and_resort, assign_base_scores


def _article(
    aid: str,
    *,
    ai_rank: int,
    search_order: int,
    source_domain: str = "other.example.com",
    category: str = "테스트",
) -> Article:
    return Article(
        article_id=aid,
        date="2026-07-14",
        category=category,
        query="q",
        title=f"title-{aid}",
        press="press",
        source_domain=source_domain,
        link=f"https://example.com/{aid}",
        ai_rank=ai_rank,
        search_order=search_order,
    )


def _ctx(weight: int = 3):
    tmp = tempfile.TemporaryDirectory()
    config_dir = Path(tmp.name)
    (config_dir / "priority_press.json").write_text(
        json.dumps({"news.einfomax.co.kr": 5, "hankyung.com": 4}, ensure_ascii=False),
        encoding="utf-8",
    )
    settings = replace(
        load_settings(),
        config_dir=config_dir,
        priority_press_bonus_weight=weight,
        logs_dir=config_dir / "logs",
    )
    logger = PipelineLogger(settings)
    return tmp, settings, logger


def test_base_percentile_bounds_small_and_large() -> None:
    tmp, settings, logger = _ctx()
    try:
        for n in (10, 200):
            articles = [
                _article(f"A{i}", ai_rank=i + 1, search_order=i) for i in range(n)
            ]
            assign_base_scores(articles, settings, logger)
            bases = [a.base_score for a in articles]
            assert all(b is not None and 1 <= b <= 100 for b in bases), bases
            assert max(bases) == 100
            assert min(bases) >= 1
    finally:
        tmp.cleanup()


def test_infomax_bonus_weighted_and_outranks_adjacent() -> None:
    tmp, settings, logger = _ctx(weight=3)
    try:
        # N이 커야 인접 base 격차가 weight 보너스보다 작아짐
        articles = [
            _article(f"P{i}", ai_rank=i + 1, search_order=i) for i in range(20)
        ]
        articles[1] = _article(
            "I1",
            ai_rank=2,
            search_order=1,
            source_domain="news.einfomax.co.kr",
        )
        plain_top = articles[0]
        assign_base_scores(articles, settings, logger)
        apply_bonus_and_resort(articles, settings, logger)

        infomax = next(a for a in articles if a.article_id == "I1")
        assert plain_top.bonus_score == 0
        assert infomax.bonus_score == 15  # 5 × 3
        assert (infomax.final_score or 0) > (plain_top.final_score or 0)
    finally:
        tmp.cleanup()


def test_single_article_base_100() -> None:
    tmp, settings, logger = _ctx()
    try:
        articles = [_article("S1", ai_rank=1, search_order=0)]
        assign_base_scores(articles, settings, logger)
        assert articles[0].base_score == 100
    finally:
        tmp.cleanup()


if __name__ == "__main__":
    test_base_percentile_bounds_small_and_large()
    test_infomax_bonus_weighted_and_outranks_adjacent()
    test_single_article_base_100()
    print("test_scoring: OK")
