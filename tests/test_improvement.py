from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.models import Article
from common.numbers import material_numbers, numbers_grounded
from common.settings import load_settings
from common.url_identity import article_key, legacy_normalize_link
from steps.body_dedupe import UnionFind, _build_tfidf_vectors, normalize_body_for_dedupe
from steps.body_text import normalize_body_shadow
from steps.hard_filter import improved_drop_reason
from steps.info_guard import annotate_dedupe_policy
from steps.search import FetchResult, search_articles
from steps.title_dedupe import is_duplicate
from steps.ai_sort_improved import _validate, _apply_row
from steps.ai_summary import _clean_summary_sentence
from steps.top_select import select_top_per_category


def _settings(**kwargs):
    base = load_settings()
    values = {
        "naver_client_id": "test-id",
        "naver_client_secret": "test-secret",
        "naver_display": 1,
        "naver_start": 1,
        "naver_end": 1,
        "naver_sleep_sec": 0,
        "naver_max_retries": 2,
        "improved_naver_display": 1,
        "naver_query_max_results": 3,
    }
    values.update(kwargs)
    return replace(base, **values)


def _config(tmp_path: Path, settings):
    config = tmp_path / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "query.json").write_text(
        json.dumps({"금리": ["국고채"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    (config / "press.json").write_text(
        json.dumps({"news.einfomax.co.kr": "인포맥스"}, ensure_ascii=False),
        encoding="utf-8",
    )
    return replace(settings, config_dir=config)


def _item(idx: str, pub: str) -> dict:
    return {
        "title": f"국고채 발행 {idx}",
        "originallink": f"https://news.einfomax.co.kr/news/articleView.html?idxno={idx}",
        "link": f"https://n.news.naver.com/article/{idx}",
        "description": "설명",
        "pubDate": pub,
    }


def _pub(day: str) -> str:
    stamp = datetime.fromisoformat(day + "T08:00:00").replace(tzinfo=ZoneInfo("Asia/Seoul"))
    return stamp.strftime("%a, %d %b %Y %H:%M:%S %z")


def test_legacy_url_collides_and_improved_keeps_idxno() -> None:
    left = "https://news.einfomax.co.kr/news/articleView.html?idxno=100001"
    right = "https://news.einfomax.co.kr/news/articleView.html?idxno=100002&utm_source=x"
    assert legacy_normalize_link(left) == legacy_normalize_link(right)
    assert article_key(left) != article_key(right)
    assert "utm_source" not in article_key(right)
    assert "idxno=100002" in article_key(right)


def test_search_distinguishes_auth_failure() -> None:
    calls = {"n": 0}

    def fetch(url, settings):
        calls["n"] += 1
        return FetchResult(http_status=401, error_type="authentication_error")

    with tempfile.TemporaryDirectory() as directory:
        result = search_articles(
            _config(Path(directory), _settings()),
            MagicMock(),
            fetch=fetch,
            sleep_fn=lambda _seconds: None,
        )
    assert result.status == "failed"
    assert result.articles == []
    assert calls["n"] == 1


def test_improved_retries_429_then_reads_later_page(tmp_path: Path) -> None:
    pages = {
        1: [_item("1", _pub("2026-12-18"))],
        2: [_item("2", _pub("2026-12-16"))],
        3: [_item("3", _pub("2026-12-15"))],
    }
    calls = {"n": 0}

    def fetch(url, settings):
        calls["n"] += 1
        if calls["n"] == 1:
            return FetchResult(http_status=429, error_type="rate_limited", retry_after=0)
        start = int(url.split("start=")[1].split("&")[0])
        return FetchResult(http_status=200, data={"total": 2, "items": pages[start]})

    settings = _config(
        tmp_path,
        _settings(
            pipeline_profile="improved",
            collect_start_date="2026-12-16",
            collect_end_date="2026-12-16",
        ),
    )
    result = search_articles(settings, MagicMock(), fetch=fetch, sleep_fn=lambda _seconds: None)
    assert [article.article_key for article in result.articles]
    assert len(result.articles) == 1
    assert "idxno=2" in result.articles[0].link
    assert result.diagnostics[0]["newer_than_window"] == 1
    assert result.diagnostics[0]["retry_count"] == 1
    assert result.diagnostics[0]["requested_at"]
    assert "in_window_links" not in result.diagnostics[0]
    assert result.status == "complete"


def test_discovery_links_are_optional(tmp_path: Path) -> None:
    def fetch(url, settings):
        return FetchResult(http_status=200, data={"total": 1, "items": [_item("7", _pub("2026-12-16"))]})

    settings = _config(
        tmp_path,
        _settings(
            pipeline_profile="legacy",
            collect_start_date="2026-12-16",
            collect_end_date="2026-12-16",
            record_search_discovery=True,
        ),
    )
    result = search_articles(settings, MagicMock(), fetch=fetch, sleep_fn=lambda _seconds: None)
    assert result.diagnostics[0]["requested_at"]
    assert result.diagnostics[0]["in_window_links"] == [
        "https://news.einfomax.co.kr/news/articleView.html?idxno=7"
    ]


def test_window_truncated_when_cap_stops_on_newer_items(tmp_path: Path) -> None:
    def fetch(url, settings):
        return FetchResult(
            http_status=200,
            data={"total": 10, "items": [_item("9", _pub("2026-12-18"))]},
        )

    settings = _config(
        tmp_path,
        _settings(
            pipeline_profile="improved",
            collect_start_date="2026-12-01",
            collect_end_date="2026-12-16",
            naver_query_max_results=1,
        ),
    )
    result = search_articles(settings, MagicMock(), fetch=fetch, sleep_fn=lambda _seconds: None)
    assert result.articles == []
    assert result.diagnostics[0]["final_status"] == "window_truncated"
    assert result.status == "partial"


def test_same_page_keeps_in_window_item_after_older_item(tmp_path: Path) -> None:
    def fetch(url, settings):
        return FetchResult(
            http_status=200,
            data={
                "total": 2,
                "items": [
                    _item("1", _pub("2026-12-01")),
                    _item("2", _pub("2026-12-16")),
                ],
            },
        )

    settings = _config(
        tmp_path,
        _settings(
            pipeline_profile="improved",
            improved_naver_display=2,
            collect_start_date="2026-12-16",
            collect_end_date="2026-12-16",
        ),
    )
    result = search_articles(settings, MagicMock(), fetch=fetch, sleep_fn=lambda _seconds: None)
    assert len(result.articles) == 1
    assert "idxno=2" in result.articles[0].article_key


def test_irs_rule_and_broad_shadow() -> None:
    settings = load_settings()

    def article(title: str, domain: str = "news.einfomax.co.kr") -> Article:
        return Article(
            article_id="A001",
            date="2026-12-16",
            category="금리",
            query="IRS 금리",
            title=title,
            press="인포맥스",
            source_domain=domain,
            link="https://news.einfomax.co.kr/news/articleView.html?idxno=1",
        )

    reason, _shadow = improved_drop_reason(
        article("IRS 금리 하락…外人 리시브에 불 스티프닝"),
        {"news.einfomax.co.kr"},
        settings,
    )
    assert reason == "noise_rule:irs_einfomax_daily"
    reason, _shadow = improved_drop_reason(
        article("IRS 금리 상대적 약세…주가 반등·CD금리 상승 등 영향"),
        {"news.einfomax.co.kr"},
        settings,
    )
    assert reason == "noise_rule:irs_einfomax_daily"
    reason, shadow = improved_drop_reason(
        article("IRS 청산 규제와 구조 변화"),
        {"news.einfomax.co.kr"},
        settings,
    )
    assert reason is None
    reason, shadow = improved_drop_reason(
        article("회사채 수요예측 마감", "example.com"),
        {"example.com"},
        settings,
    )
    assert reason is None
    assert shadow == "shadow_broad:마감"


def test_shadow_normalization_keeps_text_after_press_name() -> None:
    raw = "서두 연합뉴스 이후 발행금리 3.5%"
    assert "3.5" not in normalize_body_for_dedupe(raw)
    assert "3.5" in normalize_body_shadow(raw)


def test_numbers_treat_jo_and_eok_as_same_amount() -> None:
    assert material_numbers("2조9500억") == material_numbers("2.95조")
    assert numbers_grounded("발행 2.95조", "한도 2조 9,500억원") == []
    assert numbers_grounded("금리 6.8%", "금리 6.3%") == ["pct:6.8"]


def test_info_guard_does_not_undrop() -> None:
    settings = replace(load_settings(), pipeline_profile="improved")
    kept = Article(
        article_id="A001",
        date="2026-12-16",
        category="크레딧",
        query="후순위채",
        title="흥국화재 후순위채 금리 6.3%",
        press="매경",
        source_domain="example.com",
        link="https://example.com/1",
        body_status="full",
    )
    dropped = Article(
        article_id="A002",
        date="2026-12-16",
        category="크레딧",
        query="후순위채",
        title="흥국화재 후순위채 금리 6.8%",
        press="한경",
        source_domain="example.com",
        link="https://example.com/2",
        drop=True,
        duplicate_of="A001",
        body_tfidf_score=0.9,
        body_status="full",
    )
    stats = annotate_dedupe_policy(
        [kept, dropped],
        settings,
        {"A001": "금리 6.3%", "A002": "금리 6.8%"},
    )
    assert dropped.drop is True
    assert dropped.info_guard_candidate is True
    assert stats["applied"] is False
    assert "pct:6.8" in dropped.info_guard_evidence


def test_title_rule_regression() -> None:
    same, seq, jacc = is_duplicate("국고채 30년 입찰", "국고채 30년 입찰", 0.8, 0.6)
    assert same and seq == 1.0 and jacc == 1.0
    duplicate, _seq, _jacc = is_duplicate("국고채 입찰 결과 발표", "국고채 입찰 결과 공개", 0.8, 0.6)
    assert isinstance(duplicate, bool)


def test_union_find_chains_transitive_pair() -> None:
    uf = UnionFind(3)
    uf.union(0, 1)
    uf.union(1, 2)
    assert uf.find(0) == uf.find(2)


def test_tfidf_identical_texts_have_cosine_one() -> None:
    settings = replace(
        load_settings(),
        body_tfidf_max_features=128,
        body_tfidf_min_df=1,
        body_tfidf_ngram_min=2,
        body_tfidf_ngram_max=3,
    )
    body = "국고채 발행 금리 3.5% 수요예측 " * 20
    articles = [
        Article("A1", "2026-12-16", "금리", "q", "t", "p", "d", "https://e/1", body=body),
        Article("A2", "2026-12-16", "금리", "q", "t2", "p", "d", "https://e/2", body=body),
    ]
    vectors = _build_tfidf_vectors(articles, settings)
    dot = sum(weight * vectors[1].get(key, 0.0) for key, weight in vectors[0].items())
    assert round(dot, 6) == 1.0


def test_improved_selection_does_not_fill_quota() -> None:
    settings = replace(load_settings(), pipeline_profile="improved", importance_min_score=65)
    good = Article(
        article_id="A001",
        date="2026-12-16",
        category="금리",
        query="q",
        title="국고채",
        press="p",
        source_domain="example.com",
        link="https://example.com/1",
        primary_category="금리",
        suitability="high",
        importance_score=80,
        evaluation_status="evaluated",
        body_status="full",
    )
    weak = Article(
        article_id="A002",
        date="2026-12-16",
        category="금리",
        query="q",
        title="시황",
        press="p",
        source_domain="example.com",
        link="https://example.com/2",
        primary_category="금리",
        suitability="high",
        importance_score=40,
        evaluation_status="evaluated",
        body_status="full",
    )
    skipped = Article(
        article_id="A003",
        date="2026-12-16",
        category="외환",
        query="q",
        title="테슬라",
        press="p",
        source_domain="example.com",
        link="https://example.com/3",
        primary_category="외환",
        suitability="not_evaluated",
        evaluation_status="not_evaluated",
        body_status="full",
    )
    selected = select_top_per_category([good, weak, skipped], ["금리", "외환"], settings, MagicMock())
    assert [article.article_id for article in selected] == ["A001"]
    assert weak.rejection_reason == "below_importance"
    assert skipped.rejection_reason == "not_evaluated"


def test_improved_sort_sums_scores_and_rejects_bad_ids() -> None:
    row = {
        "article_id": "A001",
        "primary_category": "크레딧",
        "secondary_categories": ["금리"],
        "suitability": "high",
        "scores": {"impact": 24, "persistence": 20, "novelty": 16, "practical": 12, "evidence": 8},
        "evaluation_reason": "차환",
    }
    assert _validate({"items": [row]}, ["A001"]) is not None
    assert _validate({"items": [row, row]}, ["A001"]) is None
    article = Article(
        article_id="A001",
        date="2026-12-16",
        category="금리",
        query="q",
        title="후순위채",
        press="p",
        source_domain="example.com",
        link="https://example.com/1",
        body_status="full",
    )
    _apply_row(article, row)
    assert article.importance_score == 80
    assert article.primary_category == "크레딧"
    assert article.evaluation_status == "evaluated"


def test_improved_summary_does_not_cut_at_50() -> None:
    settings = replace(load_settings(), summary_bullet_max_chars=90)
    sentence = "국고채 30년물 발행 결과를 보면 발행금리 3.125%와 발행액 2.95조가 같은 문장에 남아 있다"
    cleaned = _clean_summary_sentence(sentence, settings, improved=True)
    assert "3.125%" in cleaned
    assert len(cleaned) > 50
    legacy = _clean_summary_sentence(sentence, settings, improved=False)
    assert len(legacy) == 50


def test_old_article_json_still_loads() -> None:
    article = Article.from_dict(
        {
            "article_id": "A001",
            "date": "2026-07-19",
            "category": "금리",
            "query": "q",
            "title": "t",
            "press": "p",
            "source_domain": "d.com",
            "link": "https://d.com/x",
        }
    )
    assert article.suitability == "not_evaluated"
    assert article.matched_queries == []
    assert article.importance_score is None
