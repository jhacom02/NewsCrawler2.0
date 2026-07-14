from __future__ import annotations

import gc
import hashlib
import html
import math
import re
import time
import unicodedata
import zlib
from array import array
from collections import defaultdict

from news_crawler.logger import PipelineLogger
from news_crawler.models import Article, count_active
from news_crawler.settings import Settings
from news_crawler.storage import load_json_config

# 벡터화 입력만 제한 (원문 body는 이후 AI 요약용으로 유지)
_TFIDF_TEXT_CAP = 2000
# dense float32 row 상한 (설정값이 더 커도 메모리 보호를 위해 클램프)
_MAX_FEATURES_CAP = 16384

REMOVE_TAG = re.compile(r"<.*?>")
EMAIL_PATTERN = re.compile(r"\S+@\S+")
REPORTER_PATTERN = re.compile(r"\s*[-–—]\s*[가-힣]{2,4}\s*기자.*$", re.MULTILINE)
COPYRIGHT_PATTERN = re.compile(r"(무단전재|저작권|ⓒ|Copyright|all rights reserved).*", re.IGNORECASE)
PHOTO_PATTERN = re.compile(r"\(사진=[^)]*\)|\[사진[^\]]*\]|사진\s*[:=][^\n]*")
BOILERPLATE_PATTERN = re.compile(
    r"(뉴스1|연합뉴스|뉴시스|이 기사는|기사 제보|구독|뉴스레터).*",
    re.IGNORECASE,
)
SPECIAL_REPEAT_PATTERN = re.compile(r"([^\w\s가-힣])\1{2,}")
NON_CONTENT_PATTERN = re.compile(r"[^\w\s가-힣0-9%.,+\-]")


class UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, x: int, y: int) -> None:
        rx, ry = self.find(x), self.find(y)
        if rx == ry:
            return
        if self.rank[rx] < self.rank[ry]:
            self.parent[rx] = ry
        elif self.rank[rx] > self.rank[ry]:
            self.parent[ry] = rx
        else:
            self.parent[ry] = rx
            self.rank[rx] += 1


def normalize_body_for_dedupe(body: str) -> str:
    text = unicodedata.normalize("NFKC", body)
    text = html.unescape(text)
    text = re.sub(REMOVE_TAG, " ", text)
    text = EMAIL_PATTERN.sub(" ", text)
    text = REPORTER_PATTERN.sub(" ", text)
    text = COPYRIGHT_PATTERN.sub(" ", text)
    text = PHOTO_PATTERN.sub(" ", text)
    text = BOILERPLATE_PATTERN.sub(" ", text)
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = SPECIAL_REPEAT_PATTERN.sub(r"\1", text)
    text = NON_CONTENT_PATTERN.sub(" ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def compute_body_hash(normalized_body: str) -> str:
    return hashlib.sha256(normalized_body.encode("utf-8")).hexdigest()


def _priority_score(article: Article, priority_press: dict[str, int]) -> int:
    return int(priority_press.get(article.source_domain, 0))


def pick_representative(
    articles: list[Article],
    priority_press: dict[str, int],
) -> Article:
    return max(
        articles,
        key=lambda a: (
            _priority_score(a, priority_press),
            len(a.body or ""),
            len(a.title or ""),
            -a.search_order,
        ),
    )


def _is_invalid_body(body: str | None) -> bool:
    if body is None:
        return True
    if not str(body).strip():
        return True
    return body in {"failed", "low quality"}


def _release_dropped_bodies(articles: list[Article]) -> None:
    for article in articles:
        if article.drop and article.body not in {None, "failed", "low quality"}:
            article.body = None


def _feature_index(token: str, n_features: int) -> int:
    return zlib.adler32(token.encode("utf-8")) % n_features


def _ngram_tf(
    text: str,
    analyzer: str,
    n_min: int,
    n_max: int,
    n_features: int,
) -> dict[int, float]:
    tf: dict[int, float] = {}
    if analyzer == "word":
        tokens = text.split()
        length = len(tokens)
        for n in range(n_min, n_max + 1):
            if length < n:
                continue
            for i in range(length - n + 1):
                gram = " ".join(tokens[i : i + n])
                idx = _feature_index(gram, n_features)
                tf[idx] = tf.get(idx, 0.0) + 1.0
        return tf

    length = len(text)
    for n in range(n_min, n_max + 1):
        if length < n:
            continue
        for i in range(length - n + 1):
            idx = _feature_index(text[i : i + n], n_features)
            tf[idx] = tf.get(idx, 0.0) + 1.0
    return tf


def _vectorize_text_for_dedupe(body: str) -> str:
    return normalize_body_for_dedupe(body)[:_TFIDF_TEXT_CAP]


def _build_tfidf_vectors(
    articles: list[Article],
    settings: Settings,
) -> list[dict[int, float]]:
    """
    sklearn/numpy 없이 char·word n-gram TF-IDF 벡터를 만든다.
    문서 단위로 TF를 계산해 피크 메모리를 낮춘다.
    """
    n_docs = len(articles)
    n_features = min(settings.body_tfidf_max_features, _MAX_FEATURES_CAP)
    min_df = max(1, min(settings.body_tfidf_min_df, n_docs))

    df = array("I", [0]) * n_features

    for article in articles:
        text = _vectorize_text_for_dedupe(article.body or "")
        tf = _ngram_tf(
            text,
            settings.body_tfidf_analyzer,
            settings.body_tfidf_ngram_min,
            settings.body_tfidf_ngram_max,
            n_features,
        )
        del text
        for feat_idx in tf:
            df[feat_idx] += 1
        del tf

    idf = array("f", [0.0]) * n_features
    for feat_idx, freq in enumerate(df):
        if freq < min_df:
            continue
        idf[feat_idx] = math.log((1 + n_docs) / (1 + freq)) + 1.0
    del df

    vectors: list[dict[int, float]] = []
    for article in articles:
        text = _vectorize_text_for_dedupe(article.body or "")
        tf = _ngram_tf(
            text,
            settings.body_tfidf_analyzer,
            settings.body_tfidf_ngram_min,
            settings.body_tfidf_ngram_max,
            n_features,
        )
        del text
        weighted: dict[int, float] = {}
        norm_sq = 0.0
        for feat_idx, count in tf.items():
            weight = count * idf[feat_idx]
            if weight == 0.0:
                continue
            weighted[feat_idx] = weight
            norm_sq += weight * weight
        del tf
        if norm_sq > 0.0:
            norm = math.sqrt(norm_sq)
            for feat_idx in weighted:
                weighted[feat_idx] /= norm
        vectors.append(weighted)

    return vectors


def _mark_duplicate(
    article: Article,
    *,
    reason: str,
    representative_id: str,
    similarity: float | None,
    shadow: bool,
) -> None:
    if shadow:
        article.drop_candidate = True
        article.drop_reason_candidate = reason
        article.duplicate_of_candidate = representative_id
        if similarity is not None:
            article.body_tfidf_score = round(similarity, 4)
        return
    article.drop = True
    article.drop_reason = reason
    article.duplicate_of = representative_id
    if similarity is not None:
        article.body_tfidf_score = round(similarity, 4)
    article.body = None


def _tfidf_dedupe_group(
    group: list[Article],
    settings: Settings,
    priority_press: dict[str, int],
    *,
    threshold: float,
    shadow: bool = False,
) -> tuple[int, int]:
    """한 카테고리에 대해 TF-IDF + top-k NN + Union-Find 중복 제거."""
    n = len(group)
    if n < 2:
        return 0, 0

    vectors = _build_tfidf_vectors(group, settings)

    n_neighbors = min(settings.body_nearest_neighbors, n)
    uf = UnionFind(n)
    pair_similarity: dict[tuple[int, int], float] = {}
    candidate_pairs = 0

    inverted: dict[int, list[tuple[int, float]]] = defaultdict(list)
    for doc_idx, vec in enumerate(vectors):
        for feat, weight in vec.items():
            inverted[feat].append((doc_idx, weight))

    for i, vec in enumerate(vectors):
        scores: dict[int, float] = defaultdict(float)
        for feat, weight in vec.items():
            for j, other_weight in inverted[feat]:
                if i == j:
                    continue
                scores[j] += weight * other_weight

        top = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:n_neighbors]
        for j, similarity in top:
            if i >= j:
                continue
            pair_similarity[(i, j)] = similarity
            candidate_pairs += 1
            if similarity >= threshold:
                uf.union(i, j)

    del vectors, inverted

    components: dict[int, list[int]] = defaultdict(list)
    for idx in range(n):
        components[uf.find(idx)].append(idx)

    id_to_idx = {a.article_id: idx for idx, a in enumerate(group)}
    dropped = 0

    for members in components.values():
        if len(members) == 1:
            continue

        group_articles = [group[idx] for idx in members]
        representative = pick_representative(group_articles, priority_press)
        rep_idx = id_to_idx[representative.article_id]

        for idx in members:
            article = group[idx]
            if article.article_id == representative.article_id:
                continue

            left, right = (idx, rep_idx) if idx < rep_idx else (rep_idx, idx)
            similarity = pair_similarity.get((left, right), 0.0)

            _mark_duplicate(
                article,
                reason="body_tfidf_duplicate",
                representative_id=representative.article_id,
                similarity=similarity,
                shadow=shadow,
            )
            dropped += 1

    return candidate_pairs, dropped


def dedupe_by_body(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
    *,
    shadow: bool = False,
    threshold: float | None = None,
) -> list[Article]:
    started = time.perf_counter()
    priority_press = load_json_config(settings.config_dir / "priority_press.json")
    mode = "shadow" if shadow else "live"
    cosine_threshold = (
        threshold
        if threshold is not None
        else (
            settings.body_dedupe_shadow_threshold
            if shadow
            else settings.body_tfidf_cosine_threshold
        )
    )

    input_active = count_active(articles)
    logger.info(
        f"[Step 5] body dedupe start ({mode}): input={input_active}, "
        f"threshold={cosine_threshold}"
    )

    if not shadow:
        _release_dropped_bodies(articles)
        gc.collect()

    failed_low_quality_dropped = 0
    exact_duplicate_dropped = 0
    tfidf_duplicate_dropped = 0

    valid_articles: list[Article] = []

    for article in articles:
        if article.drop:
            continue

        if _is_invalid_body(article.body):
            article.drop = True
            article.drop_reason = "body_failed_or_low_quality"
            failed_low_quality_dropped += 1
            continue

        normalized = normalize_body_for_dedupe(article.body or "")
        if len(normalized) < settings.min_body_length_for_dedupe:
            article.body = "low quality"
            article.drop = True
            article.drop_reason = "body_failed_or_low_quality"
            failed_low_quality_dropped += 1
            continue

        article.body_hash = compute_body_hash(normalized)
        valid_articles.append(article)
        del normalized

    logger.info(
        f"[Step 5] body failed/low quality dropped={failed_low_quality_dropped}"
    )

    hash_groups: dict[str, list[Article]] = defaultdict(list)
    for article in valid_articles:
        hash_groups[article.body_hash or ""].append(article)

    hash_survivors: list[Article] = []
    for group in hash_groups.values():
        if len(group) == 1:
            hash_survivors.append(group[0])
            continue

        representative = pick_representative(group, priority_press)
        hash_survivors.append(representative)
        for article in group:
            if article.article_id == representative.article_id:
                continue
            _mark_duplicate(
                article,
                reason="body_exact_duplicate",
                representative_id=representative.article_id,
                similarity=None,
                shadow=shadow,
            )
            exact_duplicate_dropped += 1

    del hash_groups, valid_articles
    gc.collect()
    logger.info(f"[Step 5] exact duplicate dropped={exact_duplicate_dropped}")

    tfidf_vectorized = len(hash_survivors)
    tfidf_candidate_pairs = 0

    if tfidf_vectorized >= 2:
        by_category: dict[str, list[Article]] = defaultdict(list)
        for article in hash_survivors:
            by_category[article.category].append(article)

        categories = sorted(
            by_category.items(),
            key=lambda item: len(item[1]),
            reverse=True,
        )

        for category, group in categories:
            if len(group) < 2:
                continue
            pairs, dropped = _tfidf_dedupe_group(
                group,
                settings,
                priority_press,
                threshold=cosine_threshold,
                shadow=shadow,
            )
            tfidf_candidate_pairs += pairs
            tfidf_duplicate_dropped += dropped
            logger.info(
                f"[Step 5] tfidf category='{category}': "
                f"docs={len(group)}, pairs={pairs}, dropped={dropped}"
            )
            gc.collect()

        del by_category

    del hash_survivors
    gc.collect()

    output_active = count_active(articles)
    elapsed = time.perf_counter() - started

    logger.info(f"[Step 5] tfidf vectorized={tfidf_vectorized}")
    logger.info(f"[Step 5] tfidf candidate pairs={tfidf_candidate_pairs}")
    logger.info(f"[Step 5] tfidf duplicate dropped={tfidf_duplicate_dropped}")
    logger.info(
        f"[Step 5] body dedupe done ({mode}): output={output_active}, elapsed={elapsed:.1f}s"
    )

    return articles
