from __future__ import annotations

from datetime import datetime

from models import Article


def build_header(date_str: str) -> str:
    return f"[{date_str}] FICC 인사이트"


def build_footer(date_str: str) -> str:
    time_part = datetime.now().strftime("%H:%M")
    return f"{date_str} {time_part} | FICC NewsCrawler 자동 전송"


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
        if article.category in grouped:
            grouped[article.category].append(article)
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

    def flush() -> None:
        nonlocal current_parts, header_used
        if not current_parts:
            return
        body = "\n\n".join(current_parts)
        if not header_used:
            text = f"{header}\n\n{body}\n\n{footer}"
            header_used = True
        else:
            text = f"{body}\n\n{footer}"
        messages.append(text)
        current_parts = []

    for section in sections:
        section_text = section["text"]
        candidate_parts = current_parts + ([section_text] if section_text else [])
        candidate_body = "\n\n".join(candidate_parts)
        prefix = header if not header_used else ""
        candidate = f"{prefix}\n\n{candidate_body}\n\n{footer}" if prefix else f"{candidate_body}\n\n{footer}"

        if current_parts and len(candidate) > max_chars:
            flush()
            candidate_parts = [section_text] if section_text else []
            candidate_body = "\n\n".join(candidate_parts)
            prefix = header if not header_used else ""
            candidate = (
                f"{prefix}\n\n{candidate_body}\n\n{footer}"
                if prefix
                else f"{candidate_body}\n\n{footer}"
            )

        if len(candidate) > max_chars and section_text:
            if current_parts:
                flush()
            messages.append(
                f"{header}\n\n{section_text}\n\n{footer}" if not header_used else f"{section_text}\n\n{footer}"
            )
            header_used = True
            continue

        if section_text:
            current_parts.append(section_text)

    flush()

    if not messages:
        messages.append(f"{header}\n\n{footer}")

    return messages
