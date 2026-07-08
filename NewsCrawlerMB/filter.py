from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from urllib.parse import urlparse

from config import CONFIG, Article
from scorer import get_press_score

REMOVE_TAG = re.compile(r"<.*?>")

OPPOSITE_PAIRS = [
    ("상승", "하락"),
    ("오름", "내림"),
    ("강세", "약세"),
    ("급등", "급락"),
    ("확대", "축소"),
    ("인상", "인하"),
    ("상향", "하향"),
    ("매수", "매도"),
    ("개선", "악화"),
    ("둔화", "가속"),
    ("흑자", "적자"),
]

SEQ_THRESHOLD = 0.8
JACCARD_THRESHOLD = 0.6


def apply_allowlist(articles: list[Article], press_allowlist: dict) -> list[Article]:
    allowed = set(press_allowlist.keys())
    return [a for a in articles if a.press_domain in allowed]


def filter_by_lookback(
    articles: list[Article],
    hours: int | None = None,
) -> list[Article]:
    lookback = hours if hours is not None else CONFIG["lookback_hours"]
    cutoff = datetime.now() - timedelta(hours=lookback)
    result = []

    for article in articles:
        pub_dt = article.pub_datetime
        if pub_dt and pub_dt >= cutoff:
            result.append(article)

    print(f"Lookback 필터: {len(articles)} → {len(result)}건 (최근 {lookback}시간)")
    return result


def normalize_title(title: str) -> str:
    t = unicodedata.normalize("NFKC", title)
    t = html.unescape(t)
    t = re.sub(REMOVE_TAG, "", t)
    t = re.sub(r"^\[[^\]]+\]\s*", "", t)
    t = re.sub(r"\([^)]*\)", "", t)
    t = re.sub(r"\[[^\]]*\]", "", t)
    t = re.sub(r"[\"'“”‘’…·ㆍ,.\-_/|:;!?]", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip().lower()


def normalize_title_for_similarity(title: str) -> str:
    t = unicodedata.normalize("NFKC", title)
    t = html.unescape(t)
    t = re.sub(REMOVE_TAG, "", t)

    for old, new in [
        ("美", "미국"), ("中", "중국"), ("日", "일본"), ("韓", "한국"), ("英", "영국"),
        ("원/달러", "원달러"), ("달러/원", "달러원"), ("원·달러", "원달러"),
        ("국채금리", "국채 금리"), ("미국채", "미 국채"), ("신용스프레드", "신용 스프레드"),
    ]:
        t = t.replace(old, new)

    t = re.sub(r"^\[[^\]]+\]\s*", "", t)
    t = re.sub(r"\b(속보|단독|종합|1보|2보|3보)\b", "", t)
    t = re.sub(r"\([^)]*\)", "", t)
    t = re.sub(r"\[[^\]]*\]", "", t)
    t = re.sub(r"[\"'“”‘’…·ㆍ,.\-_/|:;!?]", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip().lower()


def normalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    domain = re.sub(r"^(www\.)?", "", parsed.netloc)
    path = parsed.path.rstrip("/")
    return f"{domain}{path}"


def _token_jaccard(a: str, b: str) -> float:
    a_tokens = set(a.split())
    b_tokens = set(b.split())
    if not a_tokens or not b_tokens:
        return 0.0
    return len(a_tokens & b_tokens) / len(a_tokens | b_tokens)


def _has_opposite_signal(a: str, b: str) -> bool:
    for x, y in OPPOSITE_PAIRS:
        a_has_x, a_has_y = x in a, y in a
        b_has_x, b_has_y = x in b, y in b
        if a_has_x and not a_has_y and b_has_y and not b_has_x:
            return True
        if a_has_y and not a_has_x and b_has_x and not b_has_y:
            return True
    return False


def is_similar_title(title_a: str, title_b: str, threshold: float | None = None) -> bool:
    sim_threshold = threshold if threshold is not None else CONFIG["dedup_similarity_threshold"]

    a = normalize_title_for_similarity(title_a)
    b = normalize_title_for_similarity(title_b)

    if not a or not b:
        return False
    if a == b:
        return True
    if _has_opposite_signal(a, b):
        return False

    seq_score = SequenceMatcher(None, a, b).ratio()
    jaccard_score = _token_jaccard(a, b)

    return seq_score >= sim_threshold or jaccard_score >= JACCARD_THRESHOLD


def _article_sort_key(article: Article) -> tuple:
    pub_dt = article.pub_datetime or datetime.min
    press_score = get_press_score(article.press_domain, article.category)
    score = article.importance_score
    return (-score, -press_score, -pub_dt.timestamp())


def deduplicate(articles: list[Article]) -> list[Article]:
    if not articles:
        return articles

    url_map: dict[str, Article] = {}
    for article in sorted(articles, key=_article_sort_key):
        norm_url = normalize_url(article.link)
        key = norm_url or f"EMPTY_{id(article)}"
        if key not in url_map:
            url_map[key] = article

    unique_by_url = list(url_map.values())
    unique_by_url.sort(key=_article_sort_key)

    kept: list[Article] = []
    for article in unique_by_url:
        is_dup = False
        for kept_article in kept:
            if normalize_title(article.title) == normalize_title(kept_article.title):
                is_dup = True
                break
            if is_similar_title(article.title, kept_article.title):
                is_dup = True
                break
        if not is_dup:
            kept.append(article)

    print(f"중복 제거: {len(articles)} → {len(kept)}건")
    return kept
