from __future__ import annotations

from dataclasses import asdict, dataclass, field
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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Article:
        return cls(
            article_id=data["article_id"],
            date=data["date"],
            category=data["category"],
            query=data["query"],
            title=data["title"],
            press=data["press"],
            source_domain=data["source_domain"],
            link=data["link"],
            title_seq_score=data.get("title_seq_score"),
            title_jacc_score=data.get("title_jacc_score"),
            body_seq_score=data.get("body_seq_score"),
            body_jacc_score=data.get("body_jacc_score"),
            body_hash=data.get("body_hash"),
            body_tfidf_score=data.get("body_tfidf_score"),
            duplicate_of=data.get("duplicate_of"),
            ai_rank=data.get("ai_rank"),
            suitability=str(data.get("suitability") or "not_evaluated"),
            base_score=data.get("base_score"),
            bonus_score=data.get("bonus_score"),
            final_score=data.get("final_score"),
            body=data.get("body"),
            ai_summary=list(data.get("ai_summary") or []),
            drop=bool(data.get("drop", False)),
            drop_reason=data.get("drop_reason"),
            search_order=int(data.get("search_order", 0)),
            drop_candidate=bool(data.get("drop_candidate", False)),
            drop_reason_candidate=data.get("drop_reason_candidate"),
            duplicate_of_candidate=data.get("duplicate_of_candidate"),
        )


def count_active(articles: list[Article]) -> int:
    return sum(1 for a in articles if not a.drop)


def active_articles(articles: list[Article]) -> list[Article]:
    return [a for a in articles if not a.drop]
