from __future__ import annotations

import re
from datetime import datetime

from config import CONFIG, Article

PRESS_SCORE: dict[str, int] = {
    "news.einfomax.co.kr": 30,
    "thebell.co.kr": 26,
    "investchosun.com": 24,
    "newspim.com": 22,
    "yna.co.kr": 22,
    "edaily.co.kr": 20,
    "hankyung.com": 18,
    "mk.co.kr": 18,
    "sedaily.com": 18,
    "biz.chosun.com": 18,
    "news.mt.co.kr": 16,
    "dealsite.co.kr": 16,
    "biz.sbs.co.kr": 16,
    "fntimes.com": 14,
    "kbanker.co.kr": 14,
    "seoulfn.com": 12,
    "fnnews.com": 12,
    "view.asiae.co.kr": 12,
    "etoday.co.kr": 10,
    "newsis.com": 10,
    "news1.kr": 10,
    "etnews.com": 18,
    "ddaily.co.kr": 18,
    "zdnet.co.kr": 16,
    "bloter.net": 12,
    "ciokorea.com": 12,
    "aitimes.com": 10,
}

AI_PRESS_DOMAINS = {
    "etnews.com", "ddaily.co.kr", "zdnet.co.kr",
    "bloter.net", "ciokorea.com", "aitimes.com",
}

EVENT_KEYWORDS_HIGH = [
    "속보", "긴급", "단독",
    "입찰", "낙찰", "응찰률", "발행", "증액", "감액",
    "미매각", "차환", "콜 미행사", "조기상환",
    "등급 하향", "등급 전망", "워크아웃", "부실",
    "개입", "스무딩", "외환당국",
    "단순매입", "RP 매입", "유동성 공급",
    "연체율", "구조조정", "부도", "디폴트",
]

EVENT_KEYWORDS_MEDIUM = [
    "확대", "축소", "급등", "급락", "상승", "하락",
    "스프레드", "베이시스", "저평", "고평",
    "수급", "헤지", "환헤지", "조달",
]

NOISE_KEYWORDS = [
    "특징주", "목표가", "리포트", "컨센서스", "실적",
    "주가", "상한가", "하한가", "인터뷰", "기고",
    "칼럼", "오피니언", "인사", "부고", "동정",
    "이벤트", "수상", "업무협약", "MOU", "프로모션",
    "사설", "브리핑",
]

FICC_EXCEPTION_KEYWORDS = [
    "회사채", "수요예측", "차환", "미매각",
    "신종자본증권", "후순위채", "PF", "ABCP",
    "ABL", "NPL", "브릿지론", "대출채권", "펀드 환매",
]

NUMBER_PATTERN = re.compile(
    r"(\d+(?:\.\d+)?)\s*(%|bp|bps|조원|억원|만원|달러|원|년|개월)"
)


def get_press_score(domain: str, category: str) -> float:
    base = PRESS_SCORE.get(domain, 5)
    ai_category = CONFIG["ai_category"]

    if domain in AI_PRESS_DOMAINS and category != ai_category:
        return base * 0.5
    return float(base)


def _keyword_score(title: str, query: str) -> float:
    score = 0.0
    if query and query in title:
        score += 8.0
    query_tokens = set(query.split()) if query else set()
    title_tokens = set(title.split())
    if query_tokens & title_tokens:
        score += 4.0
    return score


def _event_score(title: str) -> float:
    score = 0.0
    for kw in EVENT_KEYWORDS_HIGH:
        if kw in title:
            score += 5.0
    for kw in EVENT_KEYWORDS_MEDIUM:
        if kw in title:
            score += 2.0
    return score


def _market_impact_score(title: str, description: str) -> float:
    text = f"{title} {description}"
    ficc_terms = [
        "금리", "커브", "스프레드", "환율", "유동성", "국채", "회사채",
        "IRS", "NDF", "스왑", "PF", "ABCP", "크레딧",
    ]
    return sum(2.0 for term in ficc_terms if term in text)


def _number_score(title: str, description: str) -> float:
    matches = NUMBER_PATTERN.findall(f"{title} {description}")
    return min(len(matches) * 3.0, 12.0)


def _freshness_score(pub_date: str) -> float:
    try:
        pub_dt = datetime.strptime(pub_date, "%Y-%m-%d %H:%M")
        hours_ago = (datetime.now() - pub_dt).total_seconds() / 3600
        return max(10.0 - hours_ago * 0.4, 0.0)
    except ValueError:
        return 3.0


def _noise_penalty(title: str) -> float:
    has_noise = any(kw in title for kw in NOISE_KEYWORDS)
    if not has_noise:
        return 0.0
    if any(kw in title for kw in FICC_EXCEPTION_KEYWORDS):
        return 0.0
    return 15.0


def compute_importance_score(article: Article) -> float:
    title = article.title
    description = article.description

    score = (
        get_press_score(article.press_domain, article.category)
        + _keyword_score(title, article.query)
        + _event_score(title)
        + _market_impact_score(title, description)
        + _number_score(title, description)
        + _freshness_score(article.pub_date)
        - _noise_penalty(title)
    )

    if article.press_domain in AI_PRESS_DOMAINS and article.category != CONFIG["ai_category"]:
        score -= 5.0

    return round(score, 2)


def score_articles(articles: list[Article]) -> list[Article]:
    for article in articles:
        article.importance_score = compute_importance_score(article)
    return articles


def select_top_per_category(
    articles: list[Article],
    categories: list[str],
    max_per_category: int | None = None,
    min_score: float | None = None,
) -> list[Article]:
    limit = max_per_category if max_per_category is not None else CONFIG["category_max_items"]
    threshold = min_score if min_score is not None else CONFIG["min_score"]

    selected: list[Article] = []

    for category in categories:
        category_articles = [a for a in articles if a.category == category]
        category_articles.sort(
            key=lambda a: (a.importance_score, a.pub_datetime or datetime.min),
            reverse=True,
        )

        count = 0
        for article in category_articles:
            if article.importance_score < threshold:
                continue
            selected.append(article)
            count += 1
            if count >= limit:
                break

    print(f"카테고리별 Top {limit} 선별: {len(selected)}건")
    return selected


def trim_total(
    articles: list[Article],
    max_total: int | None = None,
) -> list[Article]:
    limit = max_total if max_total is not None else CONFIG["total_max_items"]

    if len(articles) <= limit:
        return articles

    sorted_articles = sorted(
        articles,
        key=lambda a: (a.importance_score, a.pub_datetime or datetime.min),
        reverse=True,
    )
    trimmed = sorted_articles[:limit]
    print(f"전체 상한 적용: {len(articles)} → {len(trimmed)}건")
    return trimmed
