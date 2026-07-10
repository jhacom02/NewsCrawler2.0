from __future__ import annotations

import hashlib
import html
import re
import time
import unicodedata
from collections import defaultdict

from logger import PipelineLogger
from models import Article, count_active
from settings import Settings
from storage import load_json_config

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


def dedupe_by_body(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    started = time.perf_counter()
    priority_press = load_json_config(settings.config_dir / "priority_press.json")

    input_active = count_active(articles)
    logger.info(f"[Step 5] body dedupe start: input={input_active}")

    failed_low_quality_dropped = 0
    exact_duplicate_dropped = 0
    tfidf_duplicate_dropped = 0

    normalized_map: dict[str, str] = {}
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
        normalized_map[article.article_id] = normalized
        valid_articles.append(article)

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
            article.drop = True
            article.drop_reason = "body_exact_duplicate"
            article.duplicate_of = representative.article_id
            exact_duplicate_dropped += 1

    logger.info(f"[Step 5] exact duplicate dropped={exact_duplicate_dropped}")

    tfidf_vectorized = len(hash_survivors)
    tfidf_candidate_pairs = 0

    if tfidf_vectorized >= 2:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.neighbors import NearestNeighbors

        texts = [normalized_map[a.article_id] for a in hash_survivors]
        effective_min_df = min(settings.body_tfidf_min_df, tfidf_vectorized)
        effective_min_df = max(1, effective_min_df)

        vectorizer = TfidfVectorizer(
            analyzer=settings.body_tfidf_analyzer,
            ngram_range=(settings.body_tfidf_ngram_min, settings.body_tfidf_ngram_max),
            max_features=settings.body_tfidf_max_features,
            min_df=effective_min_df,
        )
        matrix = vectorizer.fit_transform(texts)

        n_neighbors = min(settings.body_nearest_neighbors, tfidf_vectorized)
        nn = NearestNeighbors(
            metric="cosine",
            algorithm="brute",
            n_neighbors=n_neighbors,
        )
        nn.fit(matrix)
        distances, indices = nn.kneighbors(matrix)

        uf = UnionFind(tfidf_vectorized)
        pair_similarity: dict[tuple[int, int], float] = {}

        for i in range(tfidf_vectorized):
            for dist, j in zip(distances[i], indices[i]):
                if i >= j:
                    continue
                similarity = 1.0 - float(dist)
                pair_similarity[(i, j)] = similarity
                tfidf_candidate_pairs += 1
                if similarity >= settings.body_tfidf_cosine_threshold:
                    uf.union(i, j)

        components: dict[int, list[int]] = defaultdict(list)
        for idx in range(tfidf_vectorized):
            components[uf.find(idx)].append(idx)

        id_to_idx = {a.article_id: idx for idx, a in enumerate(hash_survivors)}

        for members in components.values():
            if len(members) == 1:
                continue

            group_articles = [hash_survivors[idx] for idx in members]
            representative = pick_representative(group_articles, priority_press)
            rep_idx = id_to_idx[representative.article_id]

            for idx in members:
                article = hash_survivors[idx]
                if article.article_id == representative.article_id:
                    continue

                left, right = (idx, rep_idx) if idx < rep_idx else (rep_idx, idx)
                similarity = pair_similarity.get((left, right), 0.0)

                article.drop = True
                article.drop_reason = "body_tfidf_duplicate"
                article.body_tfidf_score = round(similarity, 4)
                article.duplicate_of = representative.article_id
                tfidf_duplicate_dropped += 1

    output_active = count_active(articles)
    elapsed = time.perf_counter() - started

    logger.info(f"[Step 5] tfidf vectorized={tfidf_vectorized}")
    logger.info(f"[Step 5] tfidf candidate pairs={tfidf_candidate_pairs}")
    logger.info(f"[Step 5] tfidf duplicate dropped={tfidf_duplicate_dropped}")
    logger.info(
        f"[Step 5] body dedupe done: output={output_active}, elapsed={elapsed:.1f}s"
    )

    return articles
