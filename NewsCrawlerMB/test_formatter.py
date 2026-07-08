"""formatter 결과 확인 테스트."""

from config import Article
from formatter import build_blocks, build_messages

SAMPLE_ARTICLES = [
    Article(
        category="채권/금리",
        title="50년물 4.3% 돌파…3년9개월만 최고",
        press="이투데이",
        press_domain="etoday.co.kr",
        link="https://www.etoday.co.kr/news/view/1234567",
        description="초장기 금리 상승에 커브 스티프닝 압력이 확대되고 있다.",
        pub_date="2026-07-07 17:28",
        query="KTB 금리",
        summary="초장기 금리 상승에 커브 스티프닝 압력 확대, 장기물 수급 부담 부각",
    ),
    Article(
        category="채권/금리",
        title="국채선물 저평가 구간 진입",
        press="연합인포맥스",
        press_domain="news.einfomax.co.kr",
        link="https://news.einfomax.co.kr/news/articleView.html?idxno=4423980",
        description="국채선물이 저평가 구간에 진입했다.",
        pub_date="2026-07-07 16:10",
        query="국채선물 저평",
        summary="국채선물 저평가 구간 진입, 금리 하락 기대에 베이시스 축소",
    ),
    Article(
        category="크레딧",
        title="회사채 수요예측 경쟁률 5배",
        press="더벨",
        press_domain="thebell.co.kr",
        link="https://www.thebell.co.kr/free/content/ArticleView.asp?idxno=12345",
        description="회사채 수요예측에서 경쟁률 5배를 기록했다.",
        pub_date="2026-07-07 15:00",
        query="회사채 수요예측",
        summary="회사채 수요예측 경쟁률 5배, 크레딧 수요 양호",
    ),
    Article(
        category="외환",
        title="달러원 NDF 프리미엄 확대",
        press="한국경제",
        press_domain="hankyung.com",
        link="https://www.hankyung.com/economy/article/12345",
        description="달러원 NDF 프리미엄이 확대됐다.",
        pub_date="2026-07-07 14:30",
        query="달러원 NDF",
        summary="달러원 NDF 프리미엄 확대, 환헤지 비용 상승 압력",
    ),
    Article(
        category="한국 매크로",
        title="PF 연체율 5% 돌파",
        press="이데일리",
        press_domain="edaily.co.kr",
        link="https://www.edaily.co.kr/news/read?newsId=12345",
        description="PF 연체율이 5%를 돌파했다.",
        pub_date="2026-07-07 13:00",
        query="PF 연체율",
        summary="PF 연체율 5% 돌파, 부동산 PF 리스크 부각",
    ),
]

CATEGORY_ORDER = ["채권/금리", "크레딧", "외환", "원자재", "대체자산", "한국 매크로", "금융권 AI"]


def main():
    print("===== Blocks =====")
    blocks = build_blocks(SAMPLE_ARTICLES, CATEGORY_ORDER)
    for i, block in enumerate(blocks, 1):
        print(f"\n--- Block {i} ({len(block)}자) ---")
        print(block)

    print("\n===== Messages =====")
    messages = build_messages("2026-07-08", SAMPLE_ARTICLES, CATEGORY_ORDER)
    for i, msg in enumerate(messages, 1):
        print(f"\n--- Message {i}/{len(messages)} ({len(msg)}자) ---")
        print(msg)


if __name__ == "__main__":
    main()
