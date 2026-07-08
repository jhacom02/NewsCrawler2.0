import argparse
import os
import sys
from datetime import date, datetime
from pathlib import Path

from config import CONFIG, ensure_logs_dir, get_env, load_env
from crawler import crawl_news, load_press, load_query
from filter import deduplicate, filter_by_lookback
from formatter import build_messages
from scorer import score_articles, select_top_per_category, trim_total
from summarizer import summarize_articles
from telegram_sender import send_telegram_messages

BASE_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FICC 뉴스 크롤링 및 텔레그램 전송")
    parser.add_argument("--dry-run", action="store_true", help="텔레그램 전송 없이 메시지 콘솔 출력")
    parser.add_argument("--no-telegram", action="store_true", help="텔레그램 전송 없이 실행")
    return parser.parse_args()


def _print_stats(label: str, count: int) -> None:
    print(f"  {label}: {count}건")


def run_pipeline(
    dry_run: bool = False,
    no_telegram: bool = False,
) -> int:
    load_env()
    ensure_logs_dir()

    json_dir = get_env("JSON_DIR") or str(BASE_DIR / "json")
    query_dict = load_query(os.path.join(json_dir, "query.json"))
    press_dict = load_press(os.path.join(json_dir, "press.json"))
    category_order = list(query_dict.keys())

    print("========== FICC 뉴스 파이프라인 시작 ==========")
    print(f"시각: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()

    articles = crawl_news(query_dict, press_dict)
    _print_stats("크롤링", len(articles))

    articles = filter_by_lookback(articles)
    if not articles:
        print("수집된 기사가 없습니다.")
        return 0

    articles = score_articles(articles)
    articles = deduplicate(articles)
    articles = select_top_per_category(articles, category_order)
    articles = trim_total(articles)

    if not articles:
        print("선별된 기사가 없습니다.")
        return 0

    print(f"\n최종 선별: {len(articles)}건")
    for cat in category_order:
        cnt = sum(1 for a in articles if a.category == cat)
        if cnt:
            print(f"  - {cat}: {cnt}건")

    articles = summarize_articles(articles)

    date_str = date.today().strftime("%Y-%m-%d")
    messages = build_messages(date_str, articles, category_order)

    print(f"\n메시지 생성: {len(messages)}통")
    for i, msg in enumerate(messages, 1):
        print(f"  [{i}] {len(msg)}자")

    if dry_run:
        print("\n========== DRY RUN ==========")
        for i, msg in enumerate(messages, 1):
            print(f"\n----- Message {i}/{len(messages)} -----")
            print(msg)
        print("\n========== DRY RUN END ==========")
    elif not no_telegram:
        send_telegram_messages(messages)
    else:
        print("텔레그램 전송 스킵 (--no-telegram)")

    print("\n========== 파이프라인 완료 ==========")
    return 0


def main() -> int:
    args = parse_args()

    try:
        return run_pipeline(
            dry_run=args.dry_run,
            no_telegram=args.no_telegram,
        )
    except Exception as e:
        print(f"\n오류: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
