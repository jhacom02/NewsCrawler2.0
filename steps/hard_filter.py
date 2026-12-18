from __future__ import annotations

from common.logger import PipelineLogger
from common.models import Article, count_active
from common.settings import Settings, is_improved
from common.storage import load_json_config


def hard_filter_articles(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
) -> list[Article]:
    press_path = settings.config_dir / "press.json"
    noise_path = settings.config_dir / "noise_keyword.json"
    press_dict = load_json_config(press_path)
    noise_keywords = load_json_config(noise_path)

    allowed_domains = set(press_dict.keys())
    input_active = len(articles)
    removed = 0

    logger.step("Step2.HardFilter", "하드필터 시작")

    for article in articles:
        if article.drop:
            continue

        if is_improved(settings):
            reason, shadow = improved_drop_reason(article, allowed_domains, settings)
        else:
            reason, shadow = _drop_reason(article, allowed_domains, noise_keywords), None
        if shadow and not reason:
            article.drop_candidate = True
            article.drop_reason_candidate = shadow
        if reason:
            article.drop = True
            article.drop_reason = reason
            removed += 1

    logger.step_counts(
        "Step2.HardFilter",
        input_active,
        count_active(articles),
        removed_count=removed,
    )
    return articles


def improved_drop_reason(
    article: Article,
    allowed_domains: set[str],
    settings: Settings,
) -> tuple[str | None, str | None]:
    if not article.title.strip():
        return "empty_title", None
    if not article.link.strip():
        return "empty_link", None
    if article.source_domain not in allowed_domains:
        return "press_not_allowed", None
    rules_path = settings.config_dir / "noise_rules.json"
    if not rules_path.exists():
        return _drop_reason(article, allowed_domains, load_json_config(settings.config_dir / "noise_keyword.json")), None
    rules = load_json_config(rules_path)
    title = article.title
    for keyword in rules.get("obvious") or []:
        if keyword and keyword in title:
            return f"noise_rule:{keyword}", None
    for rule in rules.get("conditional") or []:
        domains = set(rule.get("domains") or [])
        prefixes = rule.get("title_prefixes") or []
        if article.source_domain in domains and any(title.startswith(prefix) for prefix in prefixes if prefix):
            rule_id = rule.get("rule_id") or "conditional"
            return f"noise_rule:{rule_id}", None
    shadow = None
    for keyword in rules.get("shadow_broad") or []:
        if keyword and keyword in title:
            shadow = f"shadow_broad:{keyword}"
            break
    return None, shadow


def _drop_reason(
    article: Article,
    allowed_domains: set[str],
    noise_keywords: list[str],
) -> str | None:
    if not article.title.strip():
        return "empty_title"
    if not article.link.strip():
        return "empty_link"
    if article.source_domain not in allowed_domains:
        return "press_not_allowed"

    title = article.title
    for kw in noise_keywords:
        if kw and kw in title:
            return f"noise_keyword:{kw}"

    return None
