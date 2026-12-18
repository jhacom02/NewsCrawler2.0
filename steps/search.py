from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from http.client import RemoteDisconnected
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from common.logger import PipelineLogger
from common.models import Article
from common.settings import Settings, is_improved
from common.storage import load_json_config
from common.url_identity import article_key, canonical_url, legacy_normalize_link

REMOVE_TAG = re.compile(r"<.*?>")
KST = ZoneInfo("Asia/Seoul")
_FATAL = {"authentication_error", "permission_error"}
_TRANSIENT = {"network_error", "timeout", "rate_limited", "http_error"}


@dataclass
class FetchResult:
    http_status: int | None = None
    data: dict | None = None
    error_type: str | None = None
    retry_after: float | None = None

    @property
    def retryable(self) -> bool:
        if self.error_type == "http_error" and (self.http_status or 0) < 500:
            return False
        return self.error_type in _TRANSIENT


@dataclass
class SearchResult:
    articles: list[Article]
    status: str
    diagnostics: list[dict] = field(default_factory=list)
    aborted_reason: str = ""


def _extract_domain(link: str) -> str:
    domain = urlparse(link).netloc
    return re.sub(r"^(www\.)?", "", domain)


def _normalize_link(link: str) -> str:
    return legacy_normalize_link(link)


def _parse_title(raw_title: str) -> str:
    return html.unescape(re.sub(REMOVE_TAG, "", raw_title or "")).strip()


def _parse_pub_date(raw_date: str) -> datetime | None:
    if not raw_date:
        return None
    try:
        return datetime.strptime(raw_date, "%a, %d %b %Y %H:%M:%S %z")
    except ValueError:
        return None


def _pub_day(pub_dt: datetime, improved: bool) -> date:
    if improved:
        pub_dt = pub_dt.astimezone(KST)
    return pub_dt.date()


def _default_fetch(url: str, settings: Settings) -> FetchResult:
    req = Request(url)
    req.add_header("X-NCP-APIGW-API-KEY-ID", settings.naver_client_id)
    req.add_header("X-NCP-APIGW-API-KEY", settings.naver_client_secret)
    req.add_header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    req.add_header("Connection", "close")
    try:
        with urlopen(req, timeout=settings.naver_timeout_sec) as resp:
            status = getattr(resp, "status", 200)
            if status != 200:
                return FetchResult(http_status=status, error_type="http_error")
            try:
                data = json.loads(resp.read().decode("utf-8"))
            except json.JSONDecodeError:
                return FetchResult(http_status=status, error_type="invalid_response")
            if not isinstance(data, dict):
                return FetchResult(http_status=status, error_type="invalid_response")
            return FetchResult(http_status=status, data=data)
    except TimeoutError:
        return FetchResult(error_type="timeout")
    except HTTPError as exc:
        kind = "http_error"
        if exc.code == 401:
            kind = "authentication_error"
        elif exc.code == 403:
            kind = "permission_error"
        elif exc.code == 429:
            kind = "rate_limited"
        elif exc.code >= 500:
            kind = "http_error"
        retry_after = _retry_after_header(exc.headers)
        return FetchResult(http_status=exc.code, error_type=kind, retry_after=retry_after)
    except RemoteDisconnected:
        return FetchResult(error_type="network_error")
    except URLError as exc:
        reason = str(getattr(exc, "reason", "") or "")
        if "timed out" in reason.lower():
            return FetchResult(error_type="timeout")
        return FetchResult(error_type="network_error")


def _retry_after_header(headers) -> float | None:
    if headers is None:
        return None
    raw = headers.get("Retry-After")
    if not raw:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _fetch_with_retry(
    url: str,
    settings: Settings,
    fetch: Callable[[str, Settings], FetchResult],
    sleep_fn: Callable[[float], None],
    *,
    allow_retry: bool,
) -> tuple[FetchResult, int]:
    attempts = settings.naver_max_retries if allow_retry else 0
    result = FetchResult(error_type="network_error")
    retries = 0
    for attempt in range(attempts + 1):
        result = fetch(url, settings)
        if result.error_type is None or not result.retryable or attempt >= attempts:
            return result, retries
        retries += 1
        delay = result.retry_after
        if delay is None:
            delay = min(
                settings.naver_backoff_max_sec,
                settings.naver_backoff_base_sec * (2**attempt),
            )
        else:
            delay = min(delay, settings.naver_backoff_max_sec)
        sleep_fn(delay)
    return result, retries


def search_articles(
    settings: Settings,
    logger: PipelineLogger,
    *,
    fetch: Callable[[str, Settings], FetchResult] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> SearchResult:
    fetch_fn = fetch or _default_fetch
    pause = sleep_fn or time.sleep
    now = clock or time.monotonic
    improved = is_improved(settings)
    query_dict = load_json_config(settings.config_dir / "query.json")
    press_dict = load_json_config(settings.config_dir / "press.json")

    if not settings.naver_client_id or not settings.naver_client_secret:
        logger.error("NAVER 검색 자격 증명이 없습니다")
        return SearchResult(articles=[], status="failed", aborted_reason="authentication_error")

    start_date = date.fromisoformat(settings.collect_start_date)
    end_date = date.fromisoformat(settings.collect_end_date)
    logger.step("Step1.Search", f"검색 시작 (발행일 {start_date} ~ {end_date}, profile={settings.pipeline_profile})")

    articles: list[Article] = []
    seen: dict[str, Article] = {}
    diagnostics: list[dict] = []
    query_errors = 0
    date_skipped = 0
    request_count = 0
    started = now()
    request_cap = _request_cap(settings, improved)
    aborted = ""

    for category, query_list in query_dict.items():
        if aborted:
            break
        category_count = 0
        for index, query in enumerate(query_list):
            if _runtime_exceeded(settings, started, now):
                aborted = "max_runtime"
                diagnostics.append(_blank_diag(category, index, query, "partial", "max_runtime"))
                break
            if request_cap and request_count >= request_cap:
                aborted = "max_requests"
                diagnostics.append(_blank_diag(category, index, query, "partial", "max_requests"))
                break
            row, added, skipped, used = _search_query(
                settings=settings,
                category=category,
                query=query,
                query_index=index,
                press_dict=press_dict,
                seen=seen,
                articles=articles,
                start_date=start_date,
                end_date=end_date,
                fetch_fn=fetch_fn,
                pause=pause,
                improved=improved,
                request_count=request_count,
                request_cap=request_cap,
            )
            request_count += used
            date_skipped += skipped
            diagnostics.append(row)
            if row["final_status"] in _FATAL or row["error_type"] in _FATAL:
                aborted = row["error_type"] or row["final_status"]
                query_errors += 1
                break
            if row["final_status"] in _TRANSIENT | {"invalid_response", "partial", "window_truncated"}:
                if row["error_type"]:
                    query_errors += 1
            category_count += added
            logger.info(f"  [{category}] query='{query}' → {added}건 ({row['final_status']})")
        logger.info(f"  [{category}] 합계 {category_count}건")

    status = _overall_status(diagnostics, aborted)
    logger.step_counts(
        "Step1.Search",
        input_count=sum(len(v) for v in query_dict.values()),
        output_count=len(articles),
        error_count=query_errors,
        extra=f"상태 {status}, 발행일 제외 {date_skipped}건, 요청 {request_count}건",
    )
    return SearchResult(
        articles=articles,
        status=status,
        diagnostics=diagnostics,
        aborted_reason=aborted,
    )


def _request_cap(settings: Settings, improved: bool) -> int:
    if settings.naver_max_requests > 0:
        return settings.naver_max_requests
    if improved:
        return 2000
    return 0


def _runtime_exceeded(settings: Settings, started: float, now: Callable[[], float]) -> bool:
    if settings.naver_max_runtime_sec <= 0:
        return False
    return (now() - started) >= settings.naver_max_runtime_sec


def _blank_diag(category: str, query_index: int, query: str, status: str, error_type: str) -> dict:
    row = _empty_diag(category, query_index, query)
    row["final_status"] = status
    row["error_type"] = error_type
    return row


def _empty_diag(category: str, query_index: int, query: str) -> dict:
    return {
        "category": category,
        "query_id": f"{category}:{query_index}",
        "query": query,
        "request_count": 0,
        "page_count": 0,
        "http_status": None,
        "api_total": None,
        "returned_items": 0,
        "articles_in_window": 0,
        "newer_than_window": 0,
        "older_than_window": 0,
        "invalid_pub_date": 0,
        "missing_link": 0,
        "missing_title": 0,
        "duplicate_within_query": 0,
        "duplicate_across_queries": 0,
        "unique_articles_added": 0,
        "retry_count": 0,
        "error_type": "",
        "window_reached": False,
        "window_truncated": False,
        "elapsed_seconds": 0.0,
        "final_status": "empty",
        "requested_at": "",
    }


def _search_query(
    *,
    settings: Settings,
    category: str,
    query: str,
    query_index: int,
    press_dict: dict[str, str],
    seen: dict[str, Article],
    articles: list[Article],
    start_date: date,
    end_date: date,
    fetch_fn: Callable[[str, Settings], FetchResult],
    pause: Callable[[float], None],
    improved: bool,
    request_count: int,
    request_cap: int,
) -> tuple[dict, int, int, int]:
    started = time.perf_counter()
    row = _empty_diag(category, query_index, query)
    if settings.record_search_discovery:
        row["in_window_links"] = []
    display = settings.naver_display
    start = settings.naver_start
    end = settings.naver_end
    if improved:
        display = min(100, max(1, settings.improved_naver_display))
        start = 1
        end = min(1000, max(1, settings.naver_query_max_results))
    encoded_query = quote(query)
    added = 0
    date_skipped = 0
    window_reached = False
    last_status = ""
    start_index = start
    while start_index <= end:
        if request_cap and request_count + row["request_count"] >= request_cap:
            row["window_truncated"] = not window_reached
            last_status = "partial"
            break
        page_display = display
        if start_index + page_display - 1 > 1000:
            page_display = 1000 - start_index + 1
        if page_display < 1:
            break
        api_url = (
            "https://naverapihub.apigw.ntruss.com/search/v1/news"
            f"?query={encoded_query}&display={page_display}&start={start_index}&sort=date"
        )
        if not row["requested_at"]:
            row["requested_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        fetched, retries = _fetch_with_retry(
            api_url,
            settings,
            fetch_fn,
            pause,
            allow_retry=improved,
        )
        row["request_count"] += 1 + retries
        row["retry_count"] += retries
        row["page_count"] += 1
        row["http_status"] = fetched.http_status
        if fetched.error_type:
            row["error_type"] = fetched.error_type
            last_status = fetched.error_type
            break
        data = fetched.data or {}
        total = data.get("total")
        if isinstance(total, int) and row["api_total"] is None:
            row["api_total"] = total
        items = data.get("items") or []
        if not isinstance(items, list):
            row["error_type"] = "invalid_response"
            last_status = "invalid_response"
            break
        row["returned_items"] += len(items)
        if not items:
            break
        page_dates: list[date] = []
        stop_legacy = False
        for item in items:
            if not isinstance(item, dict):
                row["invalid_pub_date"] += 1
                continue
            pub_dt = _parse_pub_date(str(item.get("pubDate") or ""))
            if pub_dt is None:
                row["invalid_pub_date"] += 1
                date_skipped += 1
                if not improved:
                    continue
                continue
            pub_day = _pub_day(pub_dt, improved)
            page_dates.append(pub_day)
            if pub_day > end_date:
                row["newer_than_window"] += 1
                date_skipped += 1
                continue
            if pub_day < start_date:
                row["older_than_window"] += 1
                date_skipped += 1
                window_reached = True
                if not improved:
                    stop_legacy = True
                    break
                continue
            row["articles_in_window"] += 1
            if "in_window_links" in row:
                found = str(item.get("originallink") or item.get("link") or "").strip()
                if found:
                    row["in_window_links"].append(found)
            created, dup_kind = _add_item(
                item=item,
                pub_dt=pub_dt,
                category=category,
                query=query,
                press_dict=press_dict,
                seen=seen,
                articles=articles,
                improved=improved,
                row=row,
            )
            if dup_kind == "within":
                row["duplicate_within_query"] += 1
            elif dup_kind == "across":
                row["duplicate_across_queries"] += 1
            elif created:
                added += 1
                row["unique_articles_added"] += 1
            else:
                if not (item.get("originallink") or item.get("link")):
                    row["missing_link"] += 1
                elif not _parse_title(str(item.get("title") or "")):
                    row["missing_title"] += 1
        if improved and page_dates and min(page_dates) < start_date:
            window_reached = True
        if stop_legacy or (improved and window_reached):
            break
        if len(items) < page_display:
            break
        start_index += page_display
        pause(settings.naver_sleep_sec)
    else:
        if improved and not window_reached and row["returned_items"]:
            row["window_truncated"] = True

    if improved and start_index > end and not window_reached and row["returned_items"] and not row["error_type"]:
        row["window_truncated"] = True
    row["window_reached"] = window_reached
    row["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    row["final_status"] = _query_status(row, last_status)
    return row, added, date_skipped, row["request_count"]


def _add_item(
    *,
    item: dict,
    pub_dt: datetime,
    category: str,
    query: str,
    press_dict: dict[str, str],
    seen: dict[str, Article],
    articles: list[Article],
    improved: bool,
    row: dict,
) -> tuple[bool, str]:
    original = str(item.get("originallink") or "").strip()
    naver = str(item.get("link") or "").strip()
    link = original or naver
    if not link:
        return False, ""
    title = _parse_title(str(item.get("title") or ""))
    if not title:
        return False, ""
    key = article_key(link) if improved else legacy_normalize_link(link)
    existing = seen.get(key)
    if existing is not None:
        kind = "within" if query in existing.matched_queries else "across"
        if improved:
            if query not in existing.matched_queries:
                existing.matched_queries.append(query)
            if category not in existing.matched_categories:
                existing.matched_categories.append(category)
        elif query == existing.query:
            kind = "within"
        return False, kind
    domain = _extract_domain(link)
    press = press_dict.get(domain, domain)
    article = Article(
        article_id=f"A{len(articles) + 1:03d}",
        date=pub_dt.strftime("%Y-%m-%d %H:%M"),
        category=category,
        query=query,
        title=title,
        press=press,
        source_domain=domain,
        link=link,
        search_order=len(articles) + 1,
        canonical_url=canonical_url(link) if improved else "",
        article_key=key if improved else "",
        original_link=original,
        naver_link=naver,
        search_description=_parse_title(str(item.get("description") or "")),
        published_at=pub_dt.astimezone(KST).isoformat(timespec="seconds"),
        matched_queries=[query],
        matched_categories=[category],
        source_category=category,
        source_query=query,
    )
    seen[key] = article
    articles.append(article)
    return True, ""


def _query_status(row: dict, last_status: str) -> str:
    if row["error_type"] in _FATAL or row["error_type"] in _TRANSIENT or row["error_type"] == "invalid_response":
        if row["unique_articles_added"] or row["articles_in_window"]:
            return "partial"
        return row["error_type"]
    if row["window_truncated"]:
        return "window_truncated"
    if last_status == "partial":
        return "partial"
    if row["unique_articles_added"]:
        return "success"
    if row["articles_in_window"] and row["unique_articles_added"] == 0 and (
        row["duplicate_within_query"] or row["duplicate_across_queries"]
    ):
        return "duplicate_only"
    if row["returned_items"] and row["articles_in_window"] == 0:
        return "no_articles_in_window"
    return "empty"


def _overall_status(rows: list[dict], aborted: str) -> str:
    if not rows and aborted in _FATAL | {"authentication_error"}:
        return "failed"
    if not rows:
        return "empty" if not aborted else "failed"
    statuses = [row["final_status"] for row in rows]
    errors = _FATAL | _TRANSIENT | {"invalid_response"}
    if all(status in errors for status in statuses):
        return "failed"
    if aborted in _FATAL and not any(row["unique_articles_added"] for row in rows):
        return "failed"
    if any(status in errors or status in {"partial", "window_truncated"} for status in statuses):
        return "partial"
    if aborted in {"max_runtime", "max_requests"}:
        return "partial"
    if all(status in {"empty", "no_articles_in_window", "duplicate_only"} for status in statuses):
        return "empty"
    return "complete"
