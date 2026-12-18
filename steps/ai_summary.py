from __future__ import annotations

import re

from steps.ai_client import AIBudgetTracker, chat_completion, extract_json_content, truncate_at_sentence
from common.logger import PipelineLogger
from common.models import Article
from steps.ai_prompts import AI_SUMMARY_SYSTEM_PROMPT, build_ai_summary_user_prompt
from steps.ai_prompts_improved import AI_SUMMARY_SYSTEM_PROMPT_IMPROVED
from common.numbers import numbers_grounded
from common.settings import Settings, is_improved

SENTENCE_SPLIT = re.compile(r"(?<=[.!?。])\s+|\n+")
REPORTER_PATTERN = re.compile(r"\s*[-–—]\s*[가-힣]{2,4}\s*기자.*$")
BOILERPLATE_PATTERN = re.compile(r"(무단전재|저작권|ⓒ|Copyright).*$", re.IGNORECASE)


def summarize_articles(
    articles: list[Article],
    settings: Settings,
    logger: PipelineLogger,
    tracker: AIBudgetTracker,
) -> list[Article]:
    logger.step("Step10.AISummary", f"AI 요약 시작 ({len(articles)}건)")

    for i, article in enumerate(articles, 1):
        logger.info(f"  [{i}/{len(articles)}] {article.article_id} 요약 중")
        article.ai_summary = _summarize_one(article, settings, logger, tracker)

    logger.info("AI 요약 완료")
    return articles


def _summarize_one(
    article: Article,
    settings: Settings,
    logger: PipelineLogger,
    tracker: AIBudgetTracker,
) -> list[str]:
    improved = is_improved(settings)
    body = article.clean_body or article.body or ""
    no_body = (
        not body
        or body == "low quality"
        or body == "failed"
        or str(body).startswith("failed:")
        or (improved and article.body_status not in {"full", "partial"})
    )
    if no_body:
        article.summary_status = "no_body"
        article.summary_error = "no_body"
        logger.info(
            f"  AI summary fallback: article_id={article.article_id}, "
            f"title={article.title[:40]}, fail_reason=no_body"
        )
        return []

    truncated_body = truncate_at_sentence(body, settings.max_body_chars_for_ai)
    system_prompt = AI_SUMMARY_SYSTEM_PROMPT_IMPROVED if improved else AI_SUMMARY_SYSTEM_PROMPT
    if improved:
        user_prompt = (
            f"카테고리: {article.primary_category or article.category}\n"
            f"제목: {article.title}\n"
            f"문장별 최대 글자 수: {settings.summary_bullet_max_chars}\n"
            f"본문:\n{truncated_body}"
        )
    else:
        user_prompt = build_ai_summary_user_prompt(article.category, article.title, truncated_body)
    user_prompt = truncate_at_sentence(
        user_prompt,
        settings.max_ai_input_chars_per_request - len(system_prompt),
    )

    content, error = chat_completion(
        settings,
        tracker,
        step="ai_summary",
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        max_output_tokens=settings.ai_summary_max_output_tokens,
        category=article.category,
        article_count=1,
    )

    if content:
        try:
            parsed = extract_json_content(content)
            summary = parsed.get("ai_summary")
            minimum = 2 if improved else settings.summary_sentence_count
            maximum = 3 if improved else settings.summary_sentence_count
            if isinstance(summary, list) and len(summary) >= minimum:
                cleaned = [
                    _clean_summary_sentence(str(sentence), settings, improved=improved)
                    for sentence in summary[:maximum]
                ]
                if all(cleaned):
                    if improved:
                        missing = numbers_grounded(" ".join(cleaned), body)
                        if missing:
                            article.summary_status = "number_mismatch"
                            article.summary_error = ",".join(missing)
                            return []
                        article.summary_status = "ok"
                    return cleaned
        except (ValueError, TypeError, KeyError):
            pass

    fallback = _fallback_summary(body, settings)
    if improved:
        article.summary_status = "fallback"
        article.summary_error = error or "invalid_json"
        logger.info(
            f"  AI summary fallback: article_id={article.article_id}, "
            f"title={article.title[:40]}, fail_reason={article.summary_error}"
        )
        return []
    if fallback:
        logger.info(
            f"  AI summary fallback: article_id={article.article_id}, "
            f"title={article.title[:40]}, fail_reason={error or 'invalid_json'}"
        )
        return [fallback]

    logger.info(
        f"  AI summary fallback: article_id={article.article_id}, "
        f"title={article.title[:40]}, fail_reason=empty_fallback"
    )
    return []


def _clean_summary_sentence(text: str, settings: Settings | None = None, *, improved: bool = False) -> str:
    text = text.strip()
    text = text.replace("...", "")
    if improved:
        text = re.sub(r"\s+", " ", text).strip()
        text = text.rstrip(".").strip()
        limit = settings.summary_bullet_max_chars if settings else 90
        if len(text) > limit:
            return ""
        return text
    text = re.sub(r"[\"'()\[\]/]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text[:50]


def _fallback_summary(body: str, settings: Settings) -> str | None:
    sentence = _first_valid_sentence(body)
    if not sentence:
        return None
    preview = sentence[:100]
    if len(sentence) > 100:
        return preview + "..."
    return preview


def _first_valid_sentence(body: str) -> str | None:
    normalized = re.sub(r"\s+", " ", body).strip()
    normalized = BOILERPLATE_PATTERN.sub("", normalized)
    parts = SENTENCE_SPLIT.split(normalized)
    for part in parts:
        sentence = part.strip()
        sentence = REPORTER_PATTERN.sub("", sentence)
        sentence = sentence.replace("...", "")
        sentence = re.sub(r"\s+", " ", sentence).strip()
        if len(sentence) >= 20:
            return sentence
    if len(normalized) >= 20:
        return normalized
    return None
