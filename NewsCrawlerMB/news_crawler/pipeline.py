from __future__ import annotations

import argparse
import sys

from news_crawler.ai.client import AIBudgetTracker
from news_crawler.ai.sort import sort_articles_by_ai
from news_crawler.ai.summary import summarize_articles
from news_crawler.logger import PipelineLogger
from news_crawler.output.formatter import build_messages, build_telegram_payload
from news_crawler.output.telegram_sender import send_telegram_messages
from news_crawler.settings import load_settings
from news_crawler.steps.body_dedupe import dedupe_by_body
from news_crawler.steps.body_fetcher import fetch_article_bodies
from news_crawler.steps.dedupe import dedupe_by_title
from news_crawler.steps.hard_filter import hard_filter_articles
from news_crawler.steps.scoring import apply_bonus_and_resort, assign_base_scores
from news_crawler.steps.search import search_articles
from news_crawler.steps.top_select import select_top_per_category
from news_crawler.storage import CHECKPOINT_FILES, load_articles, load_json_config, save_articles, save_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FICC NewsCrawler 파이프라인")
    parser.add_argument("--dry-run", action="store_true", help="텔레그램 전송 없이 메시지 콘솔 출력")
    parser.add_argument("--no-telegram", action="store_true", help="텔레그램 전송 스킵")
    parser.add_argument(
        "--from-step",
        type=int,
        default=1,
        choices=range(1, 12),
        metavar="N",
        help="지정 단계부터 실행 (5 이상이면 이전 단계 결과 JSON 로드)",
    )
    return parser.parse_args()


def run_pipeline(
    *,
    dry_run: bool = False,
    no_telegram: bool = False,
    from_step: int = 1,
) -> int:
    settings = load_settings()
    logger = PipelineLogger(settings)
    tracker = AIBudgetTracker(settings=settings, logger=logger)

    query_path = settings.config_dir / "query.json"
    category_order = list(load_json_config(query_path).keys())

    logger.info("========== FICC NewsCrawler 파이프라인 시작 ==========")
    if from_step > 1:
        checkpoint = CHECKPOINT_FILES.get(from_step)
        if not checkpoint:
            logger.error(f"--from-step {from_step} 에 대한 체크포인트가 없습니다")
            return 1
        articles = load_articles(settings, checkpoint, logger)
    else:
        articles = []

    if from_step <= 1:
        articles = search_articles(settings, logger)
        save_articles(articles, settings, "01_search_raw.json", logger)

    if from_step <= 2:
        articles = hard_filter_articles(articles, settings, logger)
        save_articles(articles, settings, "02_hard_filtered.json", logger)

    if from_step <= 3:
        articles = dedupe_by_title(articles, settings, logger)
        save_articles(articles, settings, "03_title_deduped.json", logger)

    if from_step <= 4:
        articles = fetch_article_bodies(articles, settings, logger)
        save_articles(articles, settings, "04_article_text_saved.json", logger)

    if from_step <= 5:
        articles = dedupe_by_body(articles, settings, logger)
        save_articles(articles, settings, "05_body_deduped.json", logger)

    if from_step <= 6:
        articles = sort_articles_by_ai(articles, settings, logger, tracker)
        save_articles(articles, settings, "06_ai_sorted.json", logger)

    if from_step <= 7:
        articles = assign_base_scores(articles, settings, logger)
        save_articles(articles, settings, "07_scored.json", logger)

    if from_step <= 8:
        articles = apply_bonus_and_resort(articles, settings, logger)
        save_articles(articles, settings, "08_bonus_scored.json", logger)

    top_articles = articles
    if from_step <= 9:
        top_articles = select_top_per_category(articles, category_order, settings, logger)
        save_articles(top_articles, settings, "09_top3_selected.json", logger)

    if from_step <= 10:
        if not top_articles:
            logger.info("선별된 기사가 없어 요약 및 전송을 스킵합니다")
            tracker.save()
            return 0

        top_articles = summarize_articles(top_articles, settings, logger, tracker)
        save_articles(top_articles, settings, "10_ai_summarized.json", logger)
        tracker.save()

    if from_step <= 11:
        if not top_articles:
            logger.info("선별된 기사가 없어 전송을 스킵합니다")
            return 0

        payload = build_telegram_payload(settings.search_date, top_articles, category_order)
        save_json(payload, settings, "11_telegram_payload.json", logger)

        messages = build_messages(
            settings.search_date,
            top_articles,
            category_order,
            settings.telegram_max_chars,
        )
        logger.info(f"텔레그램 메시지 {len(messages)}통 생성")

        if dry_run:
            logger.info("========== DRY RUN ==========")
            for i, msg in enumerate(messages, 1):
                logger.info(f"----- Message {i}/{len(messages)} ({len(msg)}자) -----")
                print(msg)
            logger.info("========== DRY RUN END ==========")
        elif not no_telegram:
            send_telegram_messages(messages, settings, logger)
        else:
            logger.info("텔레그램 전송 스킵 (--no-telegram)")

    logger.info("========== 파이프라인 완료 ==========")
    return 0


def main() -> int:
    args = parse_args()
    try:
        return run_pipeline(
            dry_run=args.dry_run,
            no_telegram=args.no_telegram,
            from_step=args.from_step,
        )
    except Exception as exc:
        settings = load_settings()
        logger = PipelineLogger(settings)
        logger.error("파이프라인 치명적 오류", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
