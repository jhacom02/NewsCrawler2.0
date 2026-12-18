from __future__ import annotations

import json
import math
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from admin.admin import _patch_dedupe, _patch_selection
from admin.eval.kpi_metrics import dedupe_kpis, selection_kpis
from common.logger import PipelineLogger
from common.models import Article
from common.run_context import begin_run
from common.settings import load_settings
from common.storage import load_articles
from steps.ai_client import AIBudgetTracker
from steps.ai_sort_improved import _evaluate_batch
from steps.body_dedupe import UnionFind, _build_tfidf_vectors, dedupe_by_body
from steps.search import FetchResult
from tools.query_benchmark import PILOT_QUERIES, search_queries_independently
from tools.pipeline_benchmark import run_model_comparison
from steps.telegram_format import build_messages
from steps.title_dedupe import sequence_similarity, token_jaccard
from tools.pipeline_benchmark import SilentLogger, _assert_tmp
from tools.query_benchmark import call_within_cap, main as query_main
from tools.pipeline_benchmark import main as pipeline_main


def _article(article_id: str, body: str, *, order: int = 0) -> Article:
    return Article(
        article_id=article_id,
        date="2026-01-01 09:00",
        category="금리",
        query="국고채",
        title=f"제목 {article_id}",
        press="테스트",
        source_domain="example.com",
        link=f"https://example.com/{article_id}",
        body=body,
        search_order=order,
    )


def test_title_similarity_matches_definitions() -> None:
    left = "국채 금리"
    right = "국채 환율"
    from difflib import SequenceMatcher

    assert sequence_similarity(left, right) == SequenceMatcher(None, left, right).ratio()
    assert token_jaccard(left, right) == 1 / 3


def test_tfidf_formula_and_identical_cosine() -> None:
    settings = replace(
        load_settings(),
        body_tfidf_analyzer="word",
        body_tfidf_ngram_min=1,
        body_tfidf_ngram_max=1,
        body_tfidf_min_df=1,
        body_tfidf_max_features=16384,
    )
    docs = [_article("A", "alpha alpha beta"), _article("B", "alpha gamma")]
    vectors = _build_tfidf_vectors(docs, settings)
    idf_shared = math.log((1 + 2) / (1 + 2)) + 1
    idf_rare = math.log((1 + 2) / (1 + 1)) + 1
    from steps.body_dedupe import _feature_index

    shared = _feature_index("alpha", 16384)
    rare = _feature_index("beta", 16384)
    expected_raw = {shared: 2 * idf_shared, rare: 1 * idf_rare}
    norm = math.sqrt(sum(value * value for value in expected_raw.values()))
    for key, value in expected_raw.items():
        assert abs(vectors[0][key] - value / norm) < 1e-6
    same = _build_tfidf_vectors([_article("A", "같은 본문"), _article("B", "같은 본문")], settings)
    dot = sum(weight * same[1].get(key, 0.0) for key, weight in same[0].items())
    assert abs(dot - 1.0) < 1e-6


def test_topk_matches_bruteforce_when_neighbors_cover_all() -> None:
    settings = replace(
        load_settings(),
        min_body_length_for_dedupe=20,
        body_nearest_neighbors=5,
        body_tfidf_cosine_threshold=0.99,
        body_tfidf_min_df=1,
        logs_dir=Path("."),
    )
    bodies = ["가나다라마바사" * 8, "가나다라마바사아" * 8, "전혀다른문장입니다" * 8]
    articles = [_article(str(i), body, order=i) for i, body in enumerate(bodies)]
    trace: dict = {}
    dedupe_by_body(articles, settings, SilentLogger(replace(settings, logs_dir=settings.logs_dir)), trace=trace)
    vectors = _build_tfidf_vectors(articles, settings)
    brute = []
    for i in range(len(vectors)):
        for j in range(i + 1, len(vectors)):
            dot = sum(weight * vectors[j].get(key, 0.0) for key, weight in vectors[i].items())
            brute.append((articles[i].article_id, articles[j].article_id, dot))
    scored = {(item["left_id"], item["right_id"]) for item in trace["scored_pairs"]}
    assert {(left, right) for left, right, _ in brute} == scored


def test_uncomputed_pair_stays_distinct_from_stored_zero(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        min_body_length_for_dedupe=30,
        body_nearest_neighbors=1,
        body_tfidf_cosine_threshold=0.2,
        body_tfidf_min_df=1,
        logs_dir=tmp_path,
        results_dir=tmp_path,
        search_date="2026-01-01",
    )
    shared_ab = "국고채발행금리수요예측" * 30
    shared_bc = "외화유동성스왑한도통화" * 30
    articles = [
        _article("A", shared_ab + "알파만있는문장" * 8, order=0),
        _article("B", shared_ab + shared_bc, order=1),
        _article("C", shared_bc + "감마만있는문장" * 8, order=2),
    ]

    def prefer_a(group: list[Article], _priority: dict[str, int]) -> Article:
        return max(group, key=lambda item: item.article_id == "A")

    trace: dict = {}
    dedupe_by_body(articles, settings, SilentLogger(settings), picker=prefer_a, trace=trace)
    uncomputed = [
        edge
        for group in trace["groups"]
        for edge in group["edges"]
        if edge["status"] == "uncomputed"
    ]
    assert any(edge["left_id"] == "C" and edge["similarity"] is None for edge in uncomputed)
    marked = next(article for article in articles if article.article_id == "C")
    assert marked.drop and marked.body_tfidf_score == 0.0


def test_union_find_transitive_merge() -> None:
    union = UnionFind(3)
    union.union(0, 1)
    union.union(1, 2)
    assert union.find(0) == union.find(2)


def test_same_input_replay_is_stable(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        min_body_length_for_dedupe=20,
        logs_dir=tmp_path,
        body_tfidf_cosine_threshold=0.88,
    )
    body = "동일한 본문입니다. " * 20
    other = "다른 기사 본문입니다. " * 20
    first = [_article("A", body), _article("B", body), _article("C", other, order=2)]
    second = [_article("A", body), _article("B", body), _article("C", other, order=2)]
    logger = SilentLogger(settings)
    dedupe_by_body(first, settings, logger)
    dedupe_by_body(second, settings, logger)
    assert [(item.article_id, item.drop, item.drop_reason) for item in first] == [
        (item.article_id, item.drop, item.drop_reason) for item in second
    ]


def test_telegram_split_does_not_send(tmp_path: Path) -> None:
    long = "가" * 180
    articles = [
        _article("A", "본문", order=0),
        _article("B", "본문", order=1),
    ]
    articles[0].category = "금리"
    articles[1].category = "크레딧"
    articles[0].ai_summary = [long]
    articles[1].ai_summary = [long]
    with patch("urllib.request.urlopen", side_effect=AssertionError("network")):
        messages = build_messages("2026-12-18", articles, ["금리", "크레딧"], 220)
    assert len(messages) >= 2
    assert all("2026-12-18" in message for message in messages)


def test_admin_patch_keeps_existing_fields() -> None:
    existing = {
        "items": [
            {
                "source": "live_drop",
                "candidate": {"article_id": "A1", "title": "유지"},
                "representative": {"article_id": "A2"},
                "human_label": "",
                "memo": "",
                "drop_reason": "body_tfidf_duplicate",
            }
        ]
    }
    patched = _patch_dedupe(
        existing,
        {
            "items": [
                {
                    "source": "live_drop",
                    "candidate": {"article_id": "A1"},
                    "representative": {"article_id": "A2"},
                    "human_label": "duplicate",
                    "memo": "메모",
                }
            ]
        },
    )
    item = patched["items"][0]
    assert item["human_label"] == "duplicate"
    assert item["memo"] == "메모"
    assert item["drop_reason"] == "body_tfidf_duplicate"
    assert item["candidate"]["title"] == "유지"
    selection = {
        "categories": [
            {
                "category": "금리",
                "selected": [{"article_id": "A1", "human_label": "", "suitability": "high"}],
                "near_miss": [],
            }
        ]
    }
    updated = _patch_selection(
        selection,
        {"categories": [{"category": "금리", "selected": [{"article_id": "A1", "human_label": "important"}]}]},
    )
    assert updated["categories"][0]["selected"][0]["human_label"] == "important"
    assert updated["categories"][0]["selected"][0]["suitability"] == "high"


def test_kpi_without_labels_is_na() -> None:
    assert dedupe_kpis({"items": []})["pairwise_recall"]["status"] == "NA"
    assert selection_kpis({"categories": []})["precision_at_3"]["status"] == "NA"


def test_run_ids_do_not_collide_and_experiment_is_not_promoted(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        results_dir=tmp_path,
        logs_dir=tmp_path / "logs",
        search_date="2026-01-05",
    )
    first = begin_run(settings, kind="experiment")
    second = begin_run(settings, kind="experiment")
    assert first.run_id != second.run_id
    assert first.run_dir.exists() and second.run_dir.exists()
    assert first.promote is False and second.promote is False
    assert not (tmp_path / "2026-01-05" / "01_search_raw.json").exists()


def test_existing_day_root_is_kept(tmp_path: Path) -> None:
    day = tmp_path / "2026-01-06"
    day.mkdir()
    target = day / "01_search_raw.json"
    target.write_text("[]", encoding="utf-8")
    before = target.read_bytes()
    settings = replace(
        load_settings(),
        results_dir=tmp_path,
        logs_dir=tmp_path / "logs",
        search_date="2026-01-06",
    )
    context = begin_run(settings, kind="scheduled")
    assert context.promote is False
    assert target.read_bytes() == before


def test_checkpoint_load_does_not_modify_file(tmp_path: Path) -> None:
    day = tmp_path / "2026-01-07"
    day.mkdir()
    payload = [
        {
            "article_id": "A001",
            "date": "2026-01-06 10:00",
            "category": "금리",
            "query": "국고채",
            "title": "제목",
            "press": "테스트",
            "source_domain": "example.com",
            "link": "https://example.com/a",
            "body": "본문",
        }
    ]
    path = day / "04_article_text_saved.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    before = path.read_bytes()
    settings = replace(
        load_settings(),
        results_dir=tmp_path,
        logs_dir=tmp_path / "logs",
        search_date="2026-01-07",
    )
    load_articles(settings, "04_article_text_saved.json", PipelineLogger(settings))
    assert path.read_bytes() == before


def test_improved_budget_reserve_blocks_without_call(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        logs_dir=tmp_path,
        max_daily_ai_total_tokens=100,
        ai_summary_token_reserve=80,
        max_daily_ai_calls=40,
    )
    tracker = AIBudgetTracker(settings, SilentLogger(settings))
    assert tracker.can_call()
    assert tracker.can_reserve(10, 0)
    assert not tracker.can_reserve(30, 80)
    article = _article("A", "본문")
    with patch("steps.ai_sort_improved._call", side_effect=AssertionError("api")):
        _evaluate_batch([article], settings, SilentLogger(settings), tracker)
    assert article.evaluation_status == "not_evaluated"


def test_benchmark_live_flags_do_not_call_network(tmp_path: Path) -> None:
    with patch("urllib.request.urlopen", side_effect=AssertionError("network")):
        assert query_main(["--live", "--max-calls", "10"]) == 2
        assert query_main(["--live", "--max-calls", "301"]) == 2
        assert pipeline_main(["--live-model", "--max-calls", "5"]) == 2
        status, used = call_within_cap(lambda _item: None, ["a", "b", "c"], 2)
    assert status == "capped" and used == 2
    assert query_main(["--live", "--confirm-live", "--max-calls", "3", "--pages", "1"]) == 2
    try:
        _assert_tmp(tmp_path)
    except SystemExit:
        refused = True
    else:
        refused = False
    assert refused


def test_queries_stay_independent_before_cross_dedupe() -> None:
    settings = load_settings()
    from datetime import datetime
    from zoneinfo import ZoneInfo

    stamp = datetime.fromisoformat(settings.collect_start_date + "T08:00:00").replace(
        tzinfo=ZoneInfo("Asia/Seoul")
    )
    pub = stamp.strftime("%a, %d %b %Y %H:%M:%S %z")
    item = {
        "title": "국고채 금리 기사",
        "originallink": "https://news.example.com/item?idxno=1",
        "link": "https://n.news.naver.com/article/1",
        "description": "설명",
        "pubDate": pub,
    }

    def fetch(_url: str, _settings) -> FetchResult:
        return FetchResult(http_status=200, data={"total": 1, "items": [item]})

    rows = search_queries_independently(
        PILOT_QUERIES[:2],
        replace(settings, logs_dir=Path("tmp")),
        fetch,
        pages=1,
        max_calls=2,
    )
    assert len(rows[0]["articles"]) == 1
    assert len(rows[1]["articles"]) == 1
    assert rows[0]["articles"][0].link == rows[1]["articles"][0].link


def test_model_budget_blocks_before_call(tmp_path: Path) -> None:
    settings = replace(load_settings(), logs_dir=tmp_path, results_dir=tmp_path, ai_summary_token_reserve=8000)
    articles = [
        _article("A001", "국고채 발행 계획이 늘었다. " * 40),
        _article("A002", "외화 조달 비용이 달라졌다. " * 40, order=1),
    ]
    for article in articles:
        article.body_status = "full"
    with patch("steps.ai_client.requests.post", side_effect=AssertionError("api")):
        code = run_model_comparison(
            settings,
            tmp_path / "model",
            sample_size=2,
            budget_tokens=1000,
            max_calls=8,
            articles=articles,
            sample_note={"precision": "NA"},
        )
    assert code == 0
    report = json.loads((tmp_path / "model" / "budget_report.json").read_text(encoding="utf-8"))
    assert report["usage"]["legacy"]["calls"] == 0
    assert report["usage"]["improved"]["calls"] == 0
    assert report["usage"]["improved"]["unevaluated"] == 2


def test_model_comparison_writes_blind_review(tmp_path: Path) -> None:
    settings = replace(
        load_settings(),
        logs_dir=tmp_path,
        results_dir=tmp_path,
        ai_summary_token_reserve=1000,
        max_daily_ai_total_tokens=100000,
    )
    articles = [
        _article("A001", "국고채 발행 계획이 늘었다. " * 40),
        _article("A002", "외화 조달 비용이 달라졌다. " * 40, order=1),
    ]
    for article in articles:
        article.body_status = "full"

    class Response:
        status_code = 200

        def __init__(self, content: str) -> None:
            self._content = content

        def json(self):
            return {
                "choices": [{"message": {"content": self._content}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            }

    def post(_url, **kwargs):
        system = kwargs["json"]["messages"][0]["content"]
        user = kwargs["json"]["messages"][1]["content"]
        ids = sorted(set(__import__("re").findall(r"A\d+", user)))
        if "primary_category" in system:
            content = json.dumps(
                {
                    "items": [
                        {
                            "article_id": article_id,
                            "primary_category": "금리",
                            "suitability": "high",
                            "scores": {"impact": 20, "persistence": 15, "novelty": 10, "practical": 10, "evidence": 5},
                            "evaluation_reason": "발행",
                        }
                        for article_id in ids
                    ]
                },
                ensure_ascii=False,
            )
        elif "현재 카테고리" in system:
            content = json.dumps(
                {
                    "rankings": [
                        {
                            "category": "금리",
                            "items": [
                                {"article_id": article_id, "rank": index, "suitability": "high"}
                                for index, article_id in enumerate(ids, start=1)
                            ],
                        }
                    ]
                },
                ensure_ascii=False,
            )
        else:
            content = json.dumps(
                {"ai_summary": ["발행 계획이 늘었다.", "조달 비용이 달라졌다.", "수급을 더 본다."]},
                ensure_ascii=False,
            )
        return Response(content)

    with patch("steps.ai_client.requests.post", side_effect=post):
        code = run_model_comparison(
            settings,
            tmp_path / "blind",
            sample_size=2,
            budget_tokens=50000,
            max_calls=8,
            articles=articles,
            sample_note={"precision": "NA", "recall": "NA"},
        )
    assert code == 0
    review = (tmp_path / "blind" / "blind_review.csv").read_text(encoding="utf-8")
    assert "legacy" not in review and "improved" not in review
    key = json.loads((tmp_path / "blind" / "blind_key.json").read_text(encoding="utf-8"))
    assert set(key["sides"].values()) == {"legacy", "improved"}
    thresholds = (tmp_path / "blind" / "threshold_reuse.csv").read_text(encoding="utf-8")
    assert "55" in thresholds and "65" in thresholds and "75" in thresholds
