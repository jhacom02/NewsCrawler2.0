from __future__ import annotations

import html
import re
import unicodedata

_TAG = re.compile(r"<.*?>")
_LINE_NOISE = re.compile(
    r"^\s*(무단전재|저작권|ⓒ|Copyright|all rights reserved|기자\s*$|.*기자\s*[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+).*$",
    re.IGNORECASE,
)
_AI_BLOCK = re.compile(
    r"(AI\s*추천\s*뉴스|AI\s*핵심\s*요약|Key\s*Points|다른\s*기사\s*추천).*$",
    re.IGNORECASE,
)


def clean_body_for_ai(body: str) -> str:
    text = unicodedata.normalize("NFKC", body or "")
    text = html.unescape(text)
    text = _TAG.sub(" ", text)
    kept: list[str] = []
    for line in re.split(r"[\r\n]+", text):
        if _LINE_NOISE.search(line):
            continue
        if _AI_BLOCK.search(line):
            continue
        kept.append(line)
    text = " ".join(kept)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_body_shadow(body: str) -> str:
    """개선 정규화. live 해시·TF-IDF 입력으로 쓰지 않는다."""
    return clean_body_for_ai(body)


def body_status_from_legacy(body: str | None) -> str:
    if body is None or not str(body).strip():
        return "failed"
    text = str(body).strip()
    if text == "low quality":
        return "low_quality"
    if "보안" in text or "captcha" in text.lower() or "challenge" in text.lower():
        return "blocked"
    if text == "failed" or text.startswith("failed:"):
        return "failed"
    return "full"


def usable_body(article_body_status: str) -> bool:
    return article_body_status in {"full", "partial"}
