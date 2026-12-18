from __future__ import annotations

import re
import time
from json import JSONDecoder
from urllib.parse import urlparse

import requests
import trafilatura

from common.logger import PipelineLogger
from common.models import Article, count_active
from common.settings import Settings, is_improved
from common.storage import save_json
from steps.body_text import body_status_from_legacy, clean_body_for_ai

_SPECIAL_HOSTS = frozenset({"chosun.com", "biz.chosun.com", "biz.sbs.co.kr"})

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

_DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
}

_MAX_FETCH_ATTEMPTS = 3
_MIN_HTML_CHARS = 500
_CHALLENGE_MARKERS = (
    "captcha",
    "cloudflare",
    "cf-browser-verification",
    "access denied",
    "permission denied",
    "bot detection",
    "just a moment",
    "보안문자",
    "자동입력 방지",
    "로봇이 아닙니다",
    "access is denied",
)


def _normalize_body(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _fail(reason: str) -> str:
    return f"failed: {reason}"


def _host_of(url: str) -> str:
    host = (urlparse(url).netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _is_special_host(url: str) -> bool:
    return _host_of(url) in _SPECIAL_HOSTS


def _browser_headers(url: str) -> dict[str, str]:
    host = _host_of(url)
    if host == "biz.chosun.com":
        referer = "https://biz.chosun.com/"
    elif host == "biz.sbs.co.kr":
        referer = "https://biz.sbs.co.kr/"
    elif host == "chosun.com":
        referer = "https://www.chosun.com/"
    else:
        referer = "https://search.naver.com/"
    return {
        "User-Agent": _BROWSER_UA,
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,"
            "image/avif,image/webp,*/*;q=0.8"
        ),
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "Referer": referer,
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-User": "?1",
    }


def _decode_response_text(response: requests.Response) -> str:
    content = response.content or b""
    if not content:
        return ""

    candidates: list[str] = []
    apparent = (response.apparent_encoding or "").strip()
    if apparent:
        candidates.append(apparent)
    header_enc = (response.encoding or "").strip()
    if header_enc and header_enc.lower() not in {"iso-8859-1", "latin-1"}:
        candidates.append(header_enc)
    candidates.extend(["utf-8", "euc-kr", "cp949"])

    seen: set[str] = set()
    for enc in candidates:
        key = enc.lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            return content.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return content.decode("utf-8", errors="replace")


def _http_error_reason(status_code: int) -> str:
    if status_code == 403:
        return "접근 차단(403)"
    if status_code == 401:
        return "인증 필요(401)"
    if status_code == 404:
        return "페이지 없음(404)"
    if status_code == 429:
        return "요청 제한(429)"
    if 500 <= status_code < 600:
        return f"서버 오류({status_code})"
    return f"HTTP 오류({status_code})"


def _challenge_reason(html: str) -> str | None:
    lowered = html.lower()
    for marker in _CHALLENGE_MARKERS:
        if marker in lowered:
            return "보안 확인 페이지"
    return None


def _looks_like_article_html(html: str) -> bool:
    lowered = html.lower()
    signals = (
        "og:title",
        "application/ld+json",
        "fusion.globalcontent",
        "article-body",
        "newsarticle",
        "articlebody",
        'property="og:type" content="article"',
        "amp-article",
        "article_hub",
    )
    return any(sig in lowered for sig in signals)


def _validate_html(html: str) -> str | None:
    if not html or not html.strip():
        return "빈 응답"
    if len(html.strip()) < _MIN_HTML_CHARS and not _looks_like_article_html(html):
        return "빈 응답"
    challenge = _challenge_reason(html)
    if challenge:
        return challenge
    return None


def _extract_with_trafilatura(html: str) -> str | None:
    extracted = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=False,
    )
    if not extracted:
        return None
    normalized = _normalize_body(extracted)
    return normalized or None


def _parse_fusion_global_content(html: str) -> dict | None:
    marker = "Fusion.globalContent="
    idx = html.find(marker)
    if idx < 0:
        return None
    brace = html.find("{", idx + len(marker))
    if brace < 0:
        return None
    try:
        obj, _ = JSONDecoder().raw_decode(html, brace)
    except (ValueError, TypeError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _fusion_elements_to_html(global_content: dict) -> str | None:
    elements = global_content.get("content_elements")
    if not isinstance(elements, list) or not elements:
        return None

    parts: list[str] = []
    for element in elements:
        if not isinstance(element, dict):
            continue
        if element.get("type") != "text":
            continue
        content = element.get("content")
        if isinstance(content, str) and content.strip():
            parts.append(f"<p>{content.strip()}</p>")

    if not parts:
        return None

    headline = ""
    headlines = global_content.get("headlines")
    if isinstance(headlines, dict):
        basic = headlines.get("basic")
        if isinstance(basic, str):
            headline = basic.strip()

    title_html = f"<h1>{headline}</h1>" if headline else ""
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'/>"
        f"<title>{headline}</title></head><body>"
        f"{title_html}{''.join(parts)}</body></html>"
    )


def _extract_chosun_fusion_fallback(html: str) -> str | None:
    global_content = _parse_fusion_global_content(html)
    if not global_content:
        return None
    rebuilt = _fusion_elements_to_html(global_content)
    if not rebuilt:
        return None
    extracted = _extract_with_trafilatura(rebuilt)
    if extracted:
        return extracted
    elements = global_content.get("content_elements") or []
    texts = [
        e.get("content", "").strip()
        for e in elements
        if isinstance(e, dict) and e.get("type") == "text" and isinstance(e.get("content"), str)
    ]
    texts = [t for t in texts if t]
    if not texts:
        return None
    return _normalize_body(" ".join(texts))


def _sbs_article_id(url: str) -> str | None:
    path = urlparse(url).path or ""
    match = re.search(r"/(?:article_hub|article|amp/article)/(\d+)", path)
    return match.group(1) if match else None


def _sbs_amp_url(url: str) -> str | None:
    article_id = _sbs_article_id(url)
    if not article_id:
        return None
    return f"https://biz.sbs.co.kr/amp/article/{article_id}"


def _fetch_html(
    url: str,
    *,
    session: requests.Session,
    settings: Settings,
    special: bool,
) -> tuple[str | None, str | None]:
    headers = _browser_headers(url) if special else _DEFAULT_HEADERS
    last_reason = "요청 실패"
    attempts = _MAX_FETCH_ATTEMPTS if special else 1

    for attempt in range(1, attempts + 1):
        try:
            response = session.get(
                url,
                timeout=settings.openai_timeout,
                headers=headers,
                allow_redirects=True,
            )
        except requests.Timeout:
            last_reason = "요청 시간 초과"
        except requests.RequestException:
            last_reason = "요청 실패"
        else:
            if response.status_code >= 400:
                last_reason = _http_error_reason(response.status_code)
                if response.status_code < 500 and response.status_code != 429:
                    return None, last_reason
            else:
                html = _decode_response_text(response)
                invalid = _validate_html(html)
                if invalid:
                    return None, invalid
                return html, None

        if attempt < attempts:
            time.sleep(min(1.5 * attempt, 4.0))

    return None, last_reason


def _fetch_body_from_html(html: str, *, host: str) -> tuple[str | None, str | None]:
    body = _extract_with_trafilatura(html)
    if body:
        return body, None

    if host in {"chosun.com", "biz.chosun.com"}:
        body = _extract_chosun_fusion_fallback(html)
        if body:
            return body, None
        return None, "본문 추출 실패(Fusion)"

    return None, "본문 추출 실패"


def _fetch_body(link: str, settings: Settings, session: requests.Session) -> str:
    special = _is_special_host(link)
    host = _host_of(link)

    html, error = _fetch_html(link, session=session, settings=settings, special=special)
    if html is None:
        if host == "biz.sbs.co.kr":
            amp_url = _sbs_amp_url(link)
            if amp_url:
                amp_html, amp_error = _fetch_html(
                    amp_url, session=session, settings=settings, special=True
                )
                if amp_html is not None:
                    body, extract_error = _fetch_body_from_html(amp_html, host=host)
                    if body:
                        return body
                    return _fail(extract_error or "본문 추출 실패")
                return _fail(amp_error or error or "요청 실패")
        return _fail(error or "요청 실패")

    body, extract_error = _fetch_body_from_html(html, host=host)
    if body:
        return body

    if host == "biz.sbs.co.kr":
        amp_url = _sbs_amp_url(link)
        if amp_url and amp_url.rstrip("/") != link.rstrip("/"):
            amp_html, amp_error = _fetch_html(
                amp_url, session=session, settings=settings, special=True
            )
            if amp_html is not None:
                body, amp_extract_error = _fetch_body_from_html(amp_html, host=host)
                if body:
                    return body
                return _fail(amp_extract_error or extract_error or "본문 추출 실패")
            return _fail(amp_error or extract_error or "본문 추출 실패")

    return _fail(extract_error or "본문 추출 실패")


def fetch_article_bodies(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    input_active = count_active(articles)
    success = 0
    failed = 0
    low_quality = 0

    targets = [a for a in articles if not a.drop]
    logger.step("Step4.BodyFetch", f"원문 추출 시작 ({len(targets)}건)")

    with requests.Session() as session:
        for i, article in enumerate(targets, 1):
            if i % 10 == 0 or i == len(targets):
                logger.info(f"  원문 추출 진행 {i}/{len(targets)}")

            body = _fetch_body(article.link, settings, session)
            status = body_status_from_legacy(body)
            if body.startswith("failed:"):
                article.body = body
                if status == "blocked":
                    article.body_status = "blocked"
                elif article.search_description:
                    article.body_status = "snippet_only"
                else:
                    article.body_status = status
                failed += 1
            elif len(body) < settings.min_body_length_for_dedupe:
                if is_improved(settings):
                    article.body = body
                    article.body_status = "partial" if body.strip() else "failed"
                    article.clean_body = clean_body_for_ai(body)
                else:
                    article.body = "low quality"
                    article.body_status = "low_quality"
                low_quality += 1
            else:
                article.body = body
                article.body_status = "full"
                if is_improved(settings):
                    article.clean_body = clean_body_for_ai(body)
                success += 1

            if i < len(targets):
                time.sleep(settings.request_delay)

    logger.step_counts(
        "Step4.BodyFetch",
        input_active,
        count_active(articles),
        extra=f"성공 {success}건, 실패 {failed}건, 저품질 {low_quality}건",
    )
    save_json(_press_body_stats(articles), settings, "body_fetch_stats.json", logger)
    return articles


def _press_body_stats(articles: list[Article]) -> list[dict]:
    buckets: dict[str, dict] = {}
    for article in articles:
        if article.drop and not article.body_status:
            continue
        row = buckets.setdefault(
            article.source_domain or "",
            {
                "source_domain": article.source_domain,
                "attempts": 0,
                "full": 0,
                "partial": 0,
                "blocked": 0,
                "failed": 0,
                "low_quality": 0,
                "snippet_only": 0,
                "with_description": 0,
            },
        )
        row["attempts"] += 1
        status = article.body_status or "unknown"
        if status in row:
            row[status] += 1
        if article.search_description:
            row["with_description"] += 1
    return list(buckets.values())
