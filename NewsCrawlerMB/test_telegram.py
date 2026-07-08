"""텔레그램 전송 단독 테스트."""

from telegram_sender import send_telegram_message

SAMPLE_MESSAGE = """[2026-07-08] FICC 뉴스

[채권/금리]
https://news.einfomax.co.kr/news/articleView.html?idxno=4423971
미·이란 군사 충돌 격화에 코스피 4.5% 폭락…매도 사이드카 발동
- 미국-이란 군사 충돌로 위험자산 매도 확대, 코스피 4.5% 급락 및 매도 사이드카 발동"""


def main():
    from config import load_env

    load_env()
    print("텔레그램 테스트 메시지 전송...")
    success = send_telegram_message(SAMPLE_MESSAGE)
    if success:
        print("전송 성공")
    else:
        print("전송 실패")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
