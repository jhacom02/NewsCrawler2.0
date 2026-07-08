import time

import requests

from config import CONFIG, Article, get_env

SYSTEM_PROMPT = """너는 한국 FICC 트레이딩 데스크를 보조하는 뉴스 에디터다.
입력된 기사 제목과 요약문을 보고, 트레이더가 장 시작 전 바로 판단할 수 있도록 핵심 재료만 요약한다.

규칙:
- 한국어 100자 이내
- 한 문장으로 작성
- 기사에 없는 내용은 추정하지 말 것
- 금리, 커브, 스프레드, 환율, 유동성, 발행/차환, 규제, 수급 영향이 있으면 우선 반영
- 숫자, bp, %, 조원, 억원, 달러, 만기, 입찰 결과 등은 가능하면 유지
- 단순 기업 홍보, 주가 기사, 인사, 이벤트성 기사는 FICC 관련성만 짧게 판단
- 제목을 그대로 반복하지 말 것
- 출력은 요약문만 반환"""

USER_PROMPT_TEMPLATE = """카테고리: {category}
언론사: {press}
제목: {title}
기사 요약문: {description}

위 기사를 FICC 트레이더 관점에서 100자 이내로 요약해라."""


def _fallback_summary(article: Article, max_chars: int) -> str:
    source = article.description or article.title
    source = source.strip()
    if len(source) <= max_chars:
        return source
    return source[: max_chars - 1] + "…"


def _trim_summary(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1] + "…"


def summarize_article(article: Article, max_chars: int | None = None) -> str:
    limit = max_chars if max_chars is not None else CONFIG["summary_max_chars"]
    api_key = get_env("OPENAI_API_KEY")

    if not api_key:
        print(f"  [요약 skip] OPENAI_API_KEY 없음 → fallback: {article.title[:30]}...")
        return _fallback_summary(article, limit)

    user_prompt = USER_PROMPT_TEMPLATE.format(
        category=article.category,
        press=article.press,
        title=article.title,
        description=article.description or "(없음)",
    )

    try:
        response = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": CONFIG["openai_model"],
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
            },
            timeout=CONFIG["openai_timeout"],
        )

        if response.status_code == 429:
            print(f"  [요약 rate limit] fallback: {article.title[:30]}...")
            time.sleep(2)
            return _fallback_summary(article, limit)

        if response.status_code != 200:
            print(f"  [요약 실패 {response.status_code}] fallback: {article.title[:30]}...")
            return _fallback_summary(article, limit)

        content = response.json()["choices"][0]["message"]["content"]
        if not content or not content.strip():
            return _fallback_summary(article, limit)

        return _trim_summary(content, limit)

    except (requests.RequestException, KeyError, IndexError) as e:
        print(f"  [요약 예외] {e} → fallback: {article.title[:30]}...")
        return _fallback_summary(article, limit)


def summarize_articles(articles: list[Article]) -> list[Article]:
    if not articles:
        return articles

    print(f"OpenAI 요약 시작 ({len(articles)}건)...")

    for i, article in enumerate(articles, 1):
        print(f"  [{i}/{len(articles)}] {article.category} / {article.title[:40]}...")
        article.summary = summarize_article(article)
        time.sleep(0.3)

    print("요약 완료")
    return articles
