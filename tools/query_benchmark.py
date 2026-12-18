from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dataclasses import replace

from common.logger import PipelineLogger
from common.models import Article
from common.settings import load_settings
from common.storage import load_json_config
from steps.hard_filter import hard_filter_articles
from steps.search import _search_query, search_articles

COLUMNS = [
    "status",
    "mode",
    "query",
    "category",
    "api_total",
    "returned_items",
    "articles_in_window",
    "unique_articles",
    "dates",
    "page_exhausted",
    "zero_result",
    "api_error",
    "note",
]
OVERLAP_COLUMNS = [
    "status",
    "query_a",
    "query_b",
    "shared_links",
    "only_a",
    "only_b",
    "jaccard",
    "note",
]


def _assert_tmp(path: Path) -> Path:
    resolved = path.resolve()
    tmp = (ROOT / "tmp").resolve()
    if resolved != tmp and tmp not in resolved.parents:
        raise SystemExit(f"결과는 tmp/ 아래에만 저장합니다: {resolved}")
    return resolved


def call_within_cap(fetch, items: list[str], max_calls: int) -> tuple[str, int]:
    used = 0
    for item in items:
        if used >= max_calls:
            return "capped", used
        fetch(item)
        used += 1
    return "complete", used


def offline_query_stats(results: Path, out: Path) -> None:
    by_query: dict[str, dict] = {}
    links: dict[str, set[str]] = defaultdict(set)
    for day in sorted(path for path in results.iterdir() if path.is_dir()):
        path = day / "01_search_raw.json"
        if not path.exists():
            continue
        with open(path, "r", encoding="utf-8") as handle:
            articles = json.load(handle)
        for article in articles:
            query = str(article.get("query") or "")
            category = str(article.get("category") or "")
            key = f"{category}\t{query}"
            row = by_query.setdefault(
                key,
                {"category": category, "query": query, "items": 0, "dates": set()},
            )
            row["items"] += 1
            row["dates"].add(day.name)
            link = str(article.get("link") or "")
            if link:
                links[key].add(link)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "query_benchmark_results.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for key in sorted(by_query):
            row = by_query[key]
            writer.writerow(
                {
                    "status": "OFFLINE_PARTIAL",
                    "mode": "stored_search",
                    "query": row["query"],
                    "category": row["category"],
                    "api_total": "NA",
                    "returned_items": row["items"],
                    "articles_in_window": row["items"],
                    "unique_articles": len(links[key]),
                    "dates": len(row["dates"]),
                    "page_exhausted": "NA",
                    "zero_result": "NA",
                    "api_error": "NA",
                    "note": "저장본은 날짜 필터와 검색어 간 URL 중복 제거 이후다. API total, 페이지 소진, 정상 0건과 오류는 원문 응답이 없어 NA.",
                }
            )
    keys = list(links)
    with open(out / "query_overlap_stats.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OVERLAP_COLUMNS)
        writer.writeheader()
        for index, left in enumerate(keys):
            for right in keys[index + 1 :]:
                shared = len(links[left] & links[right])
                if shared == 0:
                    continue
                only_a = len(links[left] - links[right])
                only_b = len(links[right] - links[left])
                union = shared + only_a + only_b
                writer.writerow(
                    {
                        "status": "OFFLINE_PARTIAL",
                        "query_a": by_query[left]["query"],
                        "query_b": by_query[right]["query"],
                        "shared_links": shared,
                        "only_a": only_a,
                        "only_b": only_b,
                        "jaccard": f"{shared / union:.4f}" if union else "",
                        "note": "날짜를 합친 링크 집합이다. 하루 안에서는 legacy URL 중복 제거 때문에 같은 링크가 두 검색어에 남지 않는다.",
                    }
                )


PILOT_QUERIES = [
    ("금리", "국고채 금리"),
    ("금리", "국채선물 저평가"),
    ("외환", "달러원"),
    ("외환", "달러-원 NDF"),
    ("금리", "IRS 금리"),
    ("외환", "은행 외화조달"),
    ("원자재", "배출권 경매"),
    ("금융권 AI", "금융권 AI 보안"),
]


def search_queries_independently(
    pairs: list[tuple[str, str]],
    settings,
    fetch,
    *,
    pages: int,
    max_calls: int,
) -> list[dict]:
    """검색어마다 빈 seen으로 한 페이지만 받아, 앞 검색어가 뒤 결과를 지우지 않게 한다."""
    press = load_json_config(settings.config_dir / "press.json")
    start_date = date.fromisoformat(settings.collect_start_date)
    end_date = date.fromisoformat(settings.collect_end_date)
    page_settings = replace(
        settings,
        pipeline_profile="legacy",
        naver_display=10,
        naver_start=1,
        naver_end=10 * pages,
        naver_max_requests=max_calls,
    )
    logger = PipelineLogger(replace(page_settings, logs_dir=settings.logs_dir, search_date="query-benchmark"))
    rows = []
    used = 0
    for index, (category, query) in enumerate(pairs):
        if used >= max_calls:
            rows.append(
                {
                    "category": category,
                    "query": query,
                    "final_status": "partial",
                    "error_type": "max_requests",
                    "api_total": None,
                    "returned_items": 0,
                    "articles_in_window": 0,
                    "request_count": 0,
                    "page_count": 0,
                    "duplicate_within_query": 0,
                    "articles": [],
                    "page_exhausted": "",
                }
            )
            continue
        seen: dict[str, Article] = {}
        articles: list[Article] = []
        row, _added, _skipped, requests_used = _search_query(
            settings=page_settings,
            category=category,
            query=query,
            query_index=index,
            press_dict=press,
            seen=seen,
            articles=articles,
            start_date=start_date,
            end_date=end_date,
            fetch_fn=fetch,
            pause=lambda _seconds: None,
            improved=False,
            request_count=used,
            request_cap=max_calls,
        )
        used += requests_used
        short_page = row["page_count"] > 0 and row["returned_items"] < 10 * row["page_count"]
        rows.append(
            {
                "category": category,
                "query": query,
                "final_status": row["final_status"],
                "error_type": row["error_type"],
                "api_total": row["api_total"],
                "returned_items": row["returned_items"],
                "articles_in_window": row["articles_in_window"],
                "request_count": row["request_count"],
                "page_count": row["page_count"],
                "duplicate_within_query": row["duplicate_within_query"],
                "articles": articles,
                "page_exhausted": short_page or row["final_status"] in {"empty", "no_articles_in_window"},
            }
        )
    return rows


def _filter_count(articles: list[Article], settings, profile: str) -> int:
    clones = [Article.from_dict(article.to_dict()) for article in articles]
    local = replace(settings, pipeline_profile=profile, logs_dir=settings.logs_dir)
    hard_filter_articles(clones, local, PipelineLogger(local))
    return sum(1 for article in clones if not article.drop)


def write_independent_results(rows: list[dict], settings, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    links = {f"{row['category']}\t{row['query']}": {article.link for article in row["articles"] if article.link} for row in rows}
    with open(out / "query_benchmark_results.csv", "w", encoding="utf-8", newline="") as handle:
        fields = [
            "status",
            "query",
            "category",
            "api_total",
            "returned_items",
            "articles_in_window",
            "within_query_duplicates",
            "unique_before_cross_query",
            "hard_filter_legacy",
            "hard_filter_improved",
            "page_exhausted",
            "zero_result",
            "api_error",
            "parse_error",
            "requests",
            "note",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            error = row["error_type"] or ""
            writer.writerow(
                {
                    "status": row["final_status"],
                    "query": row["query"],
                    "category": row["category"],
                    "api_total": "" if row["api_total"] is None else row["api_total"],
                    "returned_items": row["returned_items"],
                    "articles_in_window": row["articles_in_window"],
                    "within_query_duplicates": row["duplicate_within_query"],
                    "unique_before_cross_query": len(row["articles"]),
                    "hard_filter_legacy": _filter_count(row["articles"], settings, "legacy"),
                    "hard_filter_improved": _filter_count(row["articles"], settings, "improved"),
                    "page_exhausted": row["page_exhausted"],
                    "zero_result": row["final_status"] in {"empty", "no_articles_in_window"} and not error,
                    "api_error": error in {"network_error", "timeout", "rate_limited", "http_error", "authentication_error", "permission_error"},
                    "parse_error": error == "invalid_response",
                    "requests": row["request_count"],
                    "note": "검색어마다 독립 수집. IRS 금리 검색 자체는 유지하고, 하드필터 열에서만 데일리 시황 제외를 본다.",
                }
            )
    keys = list(links)
    with open(out / "query_overlap_stats.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OVERLAP_COLUMNS)
        writer.writeheader()
        for index, left in enumerate(keys):
            for right in keys[index + 1 :]:
                shared = len(links[left] & links[right])
                only_a = len(links[left] - links[right])
                only_b = len(links[right] - links[left])
                union = shared + only_a + only_b
                writer.writerow(
                    {
                        "status": "LIVE" if rows else "NOT_RUN",
                        "query_a": left.split("\t", 1)[1],
                        "query_b": right.split("\t", 1)[1],
                        "shared_links": shared,
                        "only_a": only_a,
                        "only_b": only_b,
                        "jaccard": f"{shared / union:.4f}" if union else "",
                        "note": "독립 수집 이후의 검색어 간 링크 겹침. 실행 순서는 이 수치에 영향을 주지 않는다.",
                    }
                )


def run_confirmed_live(
    max_calls: int,
    out: Path,
    *,
    pages: int = 1,
    all_queries: bool = False,
    pairs: list[tuple[str, str]] | None = None,
) -> int:
    """운영 query.json은 읽기만 한다. 로그와 진단은 tmp에만 쓴다."""
    out.mkdir(parents=True, exist_ok=True)
    settings = replace(
        load_settings(),
        logs_dir=out / "_logs",
        search_date="query-benchmark",
        naver_max_requests=max_calls,
    )
    if not all_queries:
        from steps.search import _default_fetch

        rows = search_queries_independently(
            pairs or PILOT_QUERIES,
            settings,
            _default_fetch,
            pages=pages,
            max_calls=max_calls,
        )
        write_independent_results(rows, settings, out)
        print(f"pilot queries={len(pairs or PILOT_QUERIES)} pages={pages} cap={max_calls}")
        return 0
    logger = PipelineLogger(settings)
    result = search_articles(settings, logger)
    payload = {
        "status": result.status,
        "aborted_reason": result.aborted_reason,
        "articles": len(result.articles),
        "queries": result.diagnostics,
        "max_calls": max_calls,
    }
    with open(out / "live_search_diagnostics.json", "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    print(f"live status={result.status} articles={len(result.articles)} cap={max_calls}")
    return 0 if result.status != "failed" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="검색어 비교. 기본은 저장본만 읽고 API를 호출하지 않는다.")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument("--max-calls", type=int, default=8)
    parser.add_argument("--pages", type=int, default=1)
    parser.add_argument("--only", default="")
    parser.add_argument("--all-queries", action="store_true")
    parser.add_argument("--output-dir", default="")
    args = parser.parse_args(argv)
    selected = PILOT_QUERIES
    if args.only:
        wanted = {item.strip() for item in args.only.split(",") if item.strip()}
        selected = [pair for pair in PILOT_QUERIES if pair[1] in wanted]
        if not selected:
            print("지정한 검색어가 파일럿 목록에 없습니다.")
            return 2
    pilot_calls = len(selected) * max(1, args.pages)
    print(f"예상 최대 호출: {pilot_calls if args.live and not args.all_queries else (args.max_calls if args.live else 0)}")
    if args.live and args.max_calls > 300:
        print("실험 1회 호출 한도는 300 이하로 시작하십시오.")
        return 2
    if args.live and not args.confirm_live:
        print(
            "소규모 비교는 검색어 8개를 한 페이지(display 10)씩 독립 조회합니다. "
            f"예상 호출 {pilot_calls}. 결과 경로 tmp/query_benchmark_live/pilot. "
            "실행은 --live --confirm-live --max-calls 8 --pages 1 입니다."
        )
        return 2
    if args.live and args.confirm_live:
        if not args.all_queries and args.max_calls < pilot_calls:
            print(f"파일럿 호출 {pilot_calls}보다 --max-calls가 작습니다.")
            return 2
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        output = Path(args.output_dir) if args.output_dir else ROOT / "tmp" / "query_benchmark_live" / stamp
        if not output.is_absolute():
            output = ROOT / output
        return run_confirmed_live(
            args.max_calls,
            _assert_tmp(output),
            pages=args.pages,
            all_queries=args.all_queries,
            pairs=selected,
        )
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    output = Path(args.output_dir) if args.output_dir else ROOT / "tmp" / "query_benchmark" / stamp
    if not output.is_absolute():
        output = ROOT / output
    output = _assert_tmp(output)
    offline_query_stats(load_settings().results_dir, output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
