from __future__ import annotations

from datetime import datetime

from common.models import Article


def build_header(date_str: str) -> str:
    return f"[{date_str}] FICC 인사이트"


def build_footer(date_str: str) -> str:
    time_part = datetime.now().strftime("%H:%M")
    return f"{date_str} {time_part} | NewsCrawler 자동 전송"


def format_article_block(
    index: int,
    article: Article,
) -> str:
    lines = [f"{index}. {article.title.strip()}"]

    if article.ai_summary:
        for sentence in article.ai_summary:
            lines.append(f"- {sentence}")

    lines.append(f"({article.link})")
    return "\n".join(lines)


def build_category_section(
    category: str,
    articles: list[Article],
    start_index: int,
) -> tuple[str, int]:
    lines = [f"[{category}]", ""]
    current_index = start_index

    if not articles:
        return "\n".join(lines).rstrip(), current_index

    for article in articles:
        lines.append(format_article_block(current_index, article))
        lines.append("")
        current_index += 1

    return "\n".join(lines).rstrip(), current_index


def group_by_category(
    articles: list[Article],
    category_order: list[str],
) -> dict[str, list[Article]]:
    grouped = {cat: [] for cat in category_order}
    for article in articles:
        category = article.primary_category if article.primary_category in grouped else article.category
        if category in grouped:
            grouped[category].append(article)
    return grouped


def build_telegram_payload(
    date_str: str,
    articles: list[Article],
    category_order: list[str],
) -> dict:
    grouped = group_by_category(articles, category_order)
    sections: list[dict] = []
    index = 1

    for category in category_order:
        section_text, index = build_category_section(category, grouped[category], index)
        sections.append(
            {
                "category": category,
                "article_count": len(grouped[category]),
                "text": section_text,
            }
        )

    footer = build_footer(date_str)
    return {
        "date": date_str,
        "header": build_header(date_str),
        "footer": footer,
        "sections": sections,
        "articles": [a.to_dict() for a in articles],
    }


def build_messages(
    date_str: str,
    articles: list[Article],
    category_order: list[str],
    max_chars: int,
) -> list[str]:
    payload = build_telegram_payload(date_str, articles, category_order)
    header = payload["header"]
    footer = payload["footer"]
    sections = payload["sections"]

    messages: list[str] = []
    current_parts: list[str] = []
    header_used = False

    def compose(parts: list[str], *, with_header: bool, with_footer: bool) -> str:
        chunks: list[str] = []
        if with_header:
            chunks.append(header)
        body = "\n\n".join(parts)
        if body:
            chunks.append(body)
        if with_footer:
            chunks.append(footer)
        return "\n\n".join(chunks)

    def flush(*, final: bool) -> None:
        nonlocal current_parts, header_used
        if not current_parts:
            return
        messages.append(
            compose(
                current_parts,
                with_header=not header_used,
                with_footer=final,
            )
        )
        header_used = True
        current_parts = []

    remaining_with_text = sum(1 for s in sections if s["text"])

    for section in sections:
        section_text = section["text"]
        if not section_text:
            continue
        remaining_with_text -= 1
        is_last_section = remaining_with_text == 0

        candidate_parts = current_parts + [section_text]
        candidate = compose(
            candidate_parts,
            with_header=not header_used,
            with_footer=is_last_section,
        )

        if current_parts and len(candidate) > max_chars:
            flush(final=False)
            candidate_parts = [section_text]
            candidate = compose(
                candidate_parts,
                with_header=not header_used,
                with_footer=is_last_section,
            )

        if len(candidate) > max_chars:
            if current_parts:
                flush(final=False)
            messages.append(
                compose(
                    [section_text],
                    with_header=not header_used,
                    with_footer=is_last_section,
                )
            )
            header_used = True
            continue

        current_parts.append(section_text)

    flush(final=True)

    if not messages:
        messages.append(compose([], with_header=True, with_footer=True))

    return messages
