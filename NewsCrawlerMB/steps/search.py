from __future__ import annotations

import html
import json
import re
import time
from datetime import date, datetime
from http.client import RemoteDisconnected
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from common.logger import PipelineLogger
from common.models import Article
from common.settings import Settings
from common.storage import load_json_config

REMOVE_TAG = re.compile(r"<.*?>")


def _extract_domain(link: str) -> str:
    domain = urlparse(link).netloc
    return re.sub(r"^(www\.)?", "", domain)


def _normalize_link(link: str) -> str:
    parsed = urlparse(link)
    domain = re.sub(r"^(www\.)?", "", parsed.netloc)
    return f"{domain}{parsed.path.rstrip('/')}"


def _parse_title(raw_title: str) -> str:
    return html.unescape(re.sub(REMOVE_TAG, "", raw_title)).strip()


def _parse_pub_date(raw_date: str) -> datetime | None:
    if not raw_date:
        return None
    try:
        return datetime.strptime(raw_date, "%a, %d %b %Y %H:%M:%S %z")
    except ValueError:
        return None


def search_articles(settings: Settings, logger: PipelineLogger) -> list[Article]:
    query_path = settings.config_dir / "query.json"
    press_path = settings.config_dir / "press.json"
    query_dict = load_json_config(query_path)
    press_dict = load_json_config(press_path)

    if not settings.naver_client_id or not settings.naver_client_secret:
        logger.error("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET가 .env에 없습니다")
        return []

    start_date = date.fromisoformat(settings.collect_start_date)
    end_date = date.fromisoformat(settings.collect_end_date)
    logger.step(
        "Step1.Search",
        f"검색 시작 (발행일 {start_date} ~ {end_date})",
    )

    articles: list[Article] = []
    seen_links: set[str] = set()
    article_counter = 0
    query_errors = 0
    date_skipped = 0

    for category, query_list in query_dict.items():
        category_count = 0
        for query in query_list:
            query_count = 0
            try:
                query_count, skipped = _search_query(
                    settings=settings,
                    category=category,
                    query=query,
                    press_dict=press_dict,
                    seen_links=seen_links,
                    articles=articles,
                    article_counter=article_counter,
                    start_date=start_date,
                    end_date=end_date,
                )
                article_counter = len(articles)
                date_skipped += skipped
            except Exception as exc:
                query_errors += 1
                logger.exception("Step1.Search", f"쿼리 실패: {category} / {query}", exc)

            category_count += query_count
            logger.info(f"  [{category}] query='{query}' → {query_count}건")

        logger.info(f"  [{category}] 합계 {category_count}건")

    logger.step_counts(
        "Step1.Search",
        input_count=sum(len(v) for v in query_dict.values()),
        output_count=len(articles),
        error_count=query_errors,
        extra=f"중복 링크 제외 후 {len(articles)}건, 발행일 제외 {date_skipped}건",
    )
    return articles


def _search_query(
    *,
    settings: Settings,
    category: str,
    query: str,
    press_dict: dict[str, str],
    seen_links: set[str],
    articles: list[Article],
    article_counter: int,
    start_date: date,
    end_date: date,
) -> tuple[int, int]:
    added = 0
    date_skipped = 0
    encoded_query = quote(query)
    display = settings.naver_display
    start = settings.naver_start
    end = settings.naver_end
    # 발행일이 창보다 오래되면 이후 페이지도 더 오래이므로 중단
    hit_older_than_window = False

    for start_index in range(start, end + 1, display):
        if hit_older_than_window:
            break

        api_url = (
            "https://openapi.naver.com/v1/search/news.json"
            f"?query={encoded_query}&display={display}&start={start_index}&sort=date"
        )
        req = Request(api_url)
        req.add_header("X-Naver-Client-Id", settings.naver_client_id)
        req.add_header("X-Naver-Client-Secret", settings.naver_client_secret)
        req.add_header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
        req.add_header("Connection", "close")

        try:
            with urlopen(req, timeout=10) as resp:
                if resp.status != 200:
                    break
                data = json.loads(resp.read().decode("utf-8"))
        except (RemoteDisconnected, HTTPError, URLError, TimeoutError, json.JSONDecodeError):
            break

        items = data.get("items", [])
        if not items:
            break

        for item in items:
            pub_dt = _parse_pub_date(item.get("pubDate", ""))
            if pub_dt is None:
                date_skipped += 1
                continue

            pub_day = pub_dt.date()
            if pub_day > end_date:
                # 창보다 최신(이론상 드묾) → 스킵만
                date_skipped += 1
                continue
            if pub_day < start_date:
                date_skipped += 1
                hit_older_than_window = True
                break

            link = (item.get("originallink") or item.get("link") or "").strip()
            if not link:
                continue
            norm_link = _normalize_link(link)
            if norm_link in seen_links:
                continue
            seen_links.add(norm_link)

            title = _parse_title(item.get("title", ""))
            if not title:
                continue

            domain = _extract_domain(link)
            press = press_dict.get(domain, domain)

            article_counter += 1
            articles.append(
                Article(
                    article_id=f"A{article_counter:03d}",
                    date=pub_dt.strftime("%Y-%m-%d %H:%M"),
                    category=category,
                    query=query,
                    title=title,
                    press=press,
                    source_domain=domain,
                    link=link,
                    search_order=article_counter,
                )
            )
            added += 1

        time.sleep(settings.naver_sleep_sec)

    return added, date_skipped
