from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any


@dataclass
class Article:
    article_id: str
    date: str
    category: str
    query: str
    title: str
    press: str
    source_domain: str
    link: str
    title_seq_score: float | None = None
    title_jacc_score: float | None = None
    body_seq_score: float | None = None
    body_jacc_score: float | None = None
    body_hash: str | None = None
    body_tfidf_score: float | None = None
    duplicate_of: str | None = None
    ai_rank: int | None = None
    suitability: str = "not_evaluated"
    base_score: int | None = None
    bonus_score: int | None = None
    final_score: int | None = None
    body: str | None = None
    ai_summary: list[str] = field(default_factory=list)
    drop: bool = False
    drop_reason: str | None = None
    search_order: int = 0
    drop_candidate: bool = False
    drop_reason_candidate: str | None = None
    duplicate_of_candidate: str | None = None
    canonical_url: str = ""
    article_key: str = ""
    original_link: str = ""
    naver_link: str = ""
    search_description: str = ""
    published_at: str = ""
    matched_queries: list[str] = field(default_factory=list)
    matched_categories: list[str] = field(default_factory=list)
    primary_category: str = ""
    secondary_categories: list[str] = field(default_factory=list)
    source_category: str = ""
    source_query: str = ""
    body_status: str = ""
    clean_body: str = ""
    importance_score: int | None = None
    impact_score: int | None = None
    persistence_score: int | None = None
    novelty_score: int | None = None
    practical_score: int | None = None
    evidence_score: int | None = None
    event_type: str = ""
    affected_markets: list[str] = field(default_factory=list)
    time_horizon: str = ""
    business_tags: list[str] = field(default_factory=list)
    evaluation_status: str = ""
    evaluation_reason: str = ""
    input_evidence_type: str = ""
    evaluation_version: str = ""
    selection_reason: str = ""
    rejection_reason: str = ""
    summary_status: str = ""
    summary_error: str = ""
    info_guard_candidate: bool = False
    info_guard_evidence: str = ""
    dedupe_group_id: str = ""
    dedupe_edge_similarity: float | None = None
    dedupe_policy: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Article:
        kwargs: dict[str, Any] = {}
        list_fields = {
            "ai_summary",
            "matched_queries",
            "matched_categories",
            "secondary_categories",
            "affected_markets",
            "business_tags",
        }
        bool_fields = {"drop", "drop_candidate", "info_guard_candidate"}
        for item in fields(cls):
            if item.name not in data or data[item.name] is None:
                continue
            value = data[item.name]
            if item.name in list_fields:
                value = list(value or [])
            elif item.name in bool_fields:
                value = bool(value)
            elif item.name == "search_order":
                value = int(value or 0)
            elif item.name == "suitability":
                value = str(value or "not_evaluated")
            kwargs[item.name] = value
        return cls(**kwargs)


def count_active(articles: list[Article]) -> int:
    return sum(1 for a in articles if not a.drop)


def active_articles(articles: list[Article]) -> list[Article]:
    return [a for a in articles if not a.drop]
