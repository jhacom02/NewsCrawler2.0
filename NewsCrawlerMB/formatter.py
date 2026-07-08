from __future__ import annotations

import html
import re

from config import CONFIG, Article

REMOVE_TAG = re.compile(r"<.*?>")


def clean_title(title: str) -> str:
    t = html.unescape(title)
    t = re.sub(REMOVE_TAG, "", t)
    return t.strip()


def build_header(date_str: str) -> str:
    return f"[{date_str}] FICC 뉴스"


def format_article_block(
    category: str,
    article: Article,
    include_category_header: bool = True,
) -> str:
    lines = []
    if include_category_header:
        lines.append(f"[{category}]")

    lines.append(article.link)
    lines.append(clean_title(article.title))
    if article.summary:
        lines.append(f"- 요약: {article.summary}")

    return "\n".join(lines)


def group_by_category(
    articles: list[Article],
    category_order: list[str],
) -> dict[str, list[Article]]:
    grouped: dict[str, list[Article]] = {cat: [] for cat in category_order}
    for article in articles:
        if article.category in grouped:
            grouped[article.category].append(article)
    return grouped


def build_blocks(
    articles: list[Article],
    category_order: list[str],
) -> list[str]:
    grouped = group_by_category(articles, category_order)
    blocks: list[str] = []

    for category in category_order:
        category_articles = grouped.get(category, [])
        if not category_articles:
            continue

        for i, article in enumerate(category_articles):
            blocks.append(
                format_article_block(
                    category,
                    article,
                    include_category_header=(i == 0),
                )
            )

    return blocks


def build_messages(
    date_str: str,
    articles: list[Article],
    category_order: list[str],
    max_chars: int | None = None,
    max_messages: int | None = None,
) -> list[str]:
    from telegram_sender import split_message_by_blocks

    char_limit = max_chars if max_chars is not None else CONFIG["telegram_max_chars"]
    msg_limit = max_messages if max_messages is not None else CONFIG["telegram_max_messages"]

    header = build_header(date_str)
    blocks = build_blocks(articles, category_order)

    if not blocks:
        return [header]

    messages = split_message_by_blocks(header, blocks, max_chars=char_limit)

    if len(messages) > msg_limit:
        print(
            f"경고: 메시지 {len(messages)}통 → {msg_limit}통으로 제한 "
            f"(카테고리 경계 분할 재조정)"
        )
        messages = _force_split(header, blocks, char_limit, msg_limit)

    return messages


def _force_split(
    header: str,
    blocks: list[str],
    max_chars: int,
    max_messages: int,
) -> list[str]:
    from telegram_sender import split_message_by_blocks

    if max_messages <= 1:
        combined = header + "\n\n" + "\n\n".join(blocks)
        return [combined[:max_chars]]

    mid = len(blocks) // 2
    first_blocks = blocks[:mid]
    second_blocks = blocks[mid:]

    msg1_parts = split_message_by_blocks(header, first_blocks, max_chars=max_chars)
    msg2_header = header + " (계속)"
    msg2_parts = split_message_by_blocks(msg2_header, second_blocks, max_chars=max_chars)

    result = (msg1_parts + msg2_parts)[:max_messages]
    return result
