from __future__ import annotations

import html
import re
import unicodedata
from difflib import SequenceMatcher

from news_crawler.logger import PipelineLogger
from news_crawler.models import Article, count_active
from news_crawler.settings import Settings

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


def normalize_text(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = html.unescape(t)
    t = re.sub(REMOVE_TAG, "", t)
    t = re.sub(r"^\[[^\]]+\]\s*", "", t)
    t = re.sub(r"\([^)]*\)", "", t)
    t = re.sub(r"\[[^\]]*\]", "", t)
    t = re.sub(r"[\"'""''…·ㆍ,._/|:;!?-]", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip().lower()


def normalize_for_similarity(text: str) -> str:
    t = normalize_text(text)
    for old, new in [
        ("美", "미국"), ("中", "중국"), ("日", "일본"), ("韓", "한국"), ("英", "영국"),
        ("원/달러", "원달러"), ("달러/원", "달러원"), ("원·달러", "원달러"),
        ("국채금리", "국채 금리"), ("미국채", "미 국채"), ("신용스프레드", "신용 스프레드"),
    ]:
        t = t.replace(old, new)
    t = re.sub(r"\b(속보|단독|종합|1보|2보|3보)\b", "", t)
    return t.strip()


def token_jaccard(a: str, b: str) -> float:
    a_tokens = set(a.split())
    b_tokens = set(b.split())
    if not a_tokens or not b_tokens:
        return 0.0
    return len(a_tokens & b_tokens) / len(a_tokens | b_tokens)


def sequence_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _has_opposite_signal(a: str, b: str) -> bool:
    for x, y in OPPOSITE_PAIRS:
        a_has_x, a_has_y = x in a, y in a
        b_has_x, b_has_y = x in b, y in b
        if a_has_x and not a_has_y and b_has_y and not b_has_x:
            return True
        if a_has_y and not a_has_x and b_has_x and not b_has_y:
            return True
    return False


def compute_similarity(text_a: str, text_b: str) -> tuple[float, float]:
    a = normalize_for_similarity(text_a)
    b = normalize_for_similarity(text_b)
    if not a or not b:
        return 0.0, 0.0
    if _has_opposite_signal(a, b):
        return 0.0, 0.0
    return sequence_similarity(a, b), token_jaccard(a, b)


def is_duplicate(
    text_a: str,
    text_b: str,
    seq_threshold: float,
    jacc_threshold: float,
) -> tuple[bool, float, float]:
    if normalize_text(text_a) == normalize_text(text_b):
        return True, 1.0, 1.0
    seq, jacc = compute_similarity(text_a, text_b)
    return (seq >= seq_threshold or jacc >= jacc_threshold), seq, jacc


def dedupe_by_title(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    input_active = count_active(articles)
    kept: list[Article] = []
    removed = 0

    candidates = sorted(
        [a for a in articles if not a.drop],
        key=lambda a: a.search_order,
    )

    for article in candidates:
        is_dup = False
        for kept_article in kept:
            dup, seq, jacc = is_duplicate(
                article.title,
                kept_article.title,
                settings.title_sequence_threshold,
                settings.title_jaccard_threshold,
            )
            if dup:
                article.drop = True
                article.drop_reason = f"title_duplicate:seq={seq:.3f},jacc={jacc:.3f}"
                article.title_seq_score = seq
                article.title_jacc_score = jacc
                removed += 1
                is_dup = True
                break
        if not is_dup:
            kept.append(article)

    logger.step_counts(
        "Step3.TitleDedup",
        input_active,
        count_active(articles),
        removed_count=removed,
    )
    return articles


