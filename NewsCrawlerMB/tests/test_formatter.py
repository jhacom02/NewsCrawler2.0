"""formatter 결과 확인 테스트."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from news_crawler.output.formatter import build_category_section, build_messages
from news_crawler.models import Article

SAMPLE_ARTICLES = [
    Article(
        article_id="A001",
        date="2026-07-08",
        category="채권/금리",
        query="KTB 금리",
        title="50년물 4.3% 돌파…3년9개월만 최고",
        press="이투데이",
        source_domain="etoday.co.kr",
        link="https://www.etoday.co.kr/news/view/1234567",
        ai_summary=[
            "초장기 금리 상승에 커브 스티프닝 압력 확대",
            "장기물 수급 부담 부각",
            "금리 변동성 확대 우려",
        ],
        search_order=1,
    ),
    Article(
        article_id="A002",
        date="2026-07-08",
        category="채권/금리",
        query="국채선물 저평",
        title="국채선물 저평가 구간 진입",
        press="연합인포맥스",
        source_domain="news.einfomax.co.kr",
        link="https://news.einfomax.co.kr/news/articleView.html?idxno=4423980",
        ai_summary=[
            "국채선물 저평가 구간 진입",
            "금리 하락 기대에 베이시스 축소",
            "장기물 매수 수요 확대 전망",
        ],
        search_order=2,
    ),
    Article(
        article_id="A003",
        date="2026-07-08",
        category="크레딧",
        query="회사채 수요예측",
        title="회사채 수요예측 경쟁률 5배",
        press="더벨",
        source_domain="thebell.co.kr",
        link="https://www.thebell.co.kr/free/content/ArticleView.asp?idxno=12345",
        ai_summary=[
            "회사채 수요예측 경쟁률 5배",
            "크레딧 수요 양호",
            "스프레드 축소 기대",
        ],
        search_order=3,
    ),
    Article(
        article_id="A004",
        date="2026-07-08",
        category="외환",
        query="달러원 NDF",
        title="달러원 NDF 프리미엄 확대",
        press="한국경제",
        source_domain="hankyung.com",
        link="https://www.hankyung.com/economy/article/12345",
        ai_summary=[],
        search_order=4,
    ),
]

CATEGORY_ORDER = [
    "채권/금리",
    "크레딧",
    "외환",
    "원자재",
    "대체자산",
    "한국 매크로",
    "금융권 AI",
]


def build_blocks(articles, category_order):
    grouped = {cat: [] for cat in category_order}
    for article in articles:
        if article.category in grouped:
            grouped[article.category].append(article)

    blocks = []
    index = 1
    for category in category_order:
        section, index = build_category_section(category, grouped[category], index)
        blocks.append(section)
    return blocks


def main():
    print("===== Blocks =====")
    blocks = build_blocks(SAMPLE_ARTICLES, CATEGORY_ORDER)
    for i, block in enumerate(blocks, 1):
        print(f"\n--- Block {i} ({len(block)}자) ---")
        print(block)

    print("\n===== Messages =====")
    messages = build_messages("2026-07-08", SAMPLE_ARTICLES, CATEGORY_ORDER, max_chars=4000)
    for i, msg in enumerate(messages, 1):
        print(f"\n--- Message {i}/{len(messages)} ({len(msg)}자) ---")
        print(msg)


if __name__ == "__main__":
    main()
