"""텔레그램 전송 단독 테스트."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from news_crawler.logger import PipelineLogger
from news_crawler.settings import load_settings
from news_crawler.output.telegram_sender import send_telegram_message

SAMPLE_MESSAGE = """[2026-07-08] FICC 인사이트

[채권/금리]

1. 미·이란 군사 충돌 격화에 코스피 4.5% 폭락
- 위험자산 매도 확대
- 변동성 확대 우려
- 금리 하락 압력 부각
(https://news.einfomax.co.kr/news/articleView.html?idxno=4423971)

2026-07-08 05:00 | FICC NewsCrawler 자동 전송"""


def main():
    settings = load_settings()
    logger = PipelineLogger(settings)
    print("텔레그램 테스트 메시지 전송...")
    success = send_telegram_message(SAMPLE_MESSAGE, settings, logger)
    if success:
        print("전송 성공")
    else:
        print("전송 실패")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
