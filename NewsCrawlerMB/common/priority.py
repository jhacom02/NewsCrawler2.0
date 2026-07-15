from __future__ import annotations

from common.models import Article
from common.storage import load_json_config
from common.settings import Settings


def load_priority_press(settings: Settings) -> dict[str, int]:
    raw = load_json_config(settings.config_dir / "priority_press.json")
    return {str(k): int(v) for k, v in raw.items()}


def priority_score(article: Article, priority_press: dict[str, int]) -> int:
    return int(priority_press.get(article.source_domain, 0))


def pick_representative(
    articles: list[Article],
    priority_press: dict[str, int],
) -> Article:
    """priority(높을수록 우선) → 최신 date → 선순위 search_order."""
    return max(
        articles,
        key=lambda a: (
            priority_score(a, priority_press),
            a.date or "",
            -a.search_order,
        ),
    )
