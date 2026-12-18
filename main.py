from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

for _blas_key in (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ.setdefault(_blas_key, "1")

from dataclasses import replace

from common.dates import rest_day_reason
from common.logger import PipelineLogger
from common.run_context import begin_run, current_run, finish_run, set_promote_for_search
from common.settings import Settings, is_improved, load_settings, results_day_dir
from common.storage import (
    CHECKPOINT_FILES,
    load_articles,
    load_json_config,
    save_articles,
    save_json,
)
from admin.eval.dedupe_review import build_dedupe_review
from admin.eval.selection_review import build_selection_review
from steps.ai_client import AIBudgetTracker
from steps.ai_sort import sort_articles_by_ai
from steps.ai_summary import summarize_articles
from steps.body_dedupe import dedupe_by_body
from steps.body_fetch import fetch_article_bodies
from steps.excel_export import export_excel
from steps.hard_filter import hard_filter_articles
from steps.scoring import apply_bonus_and_resort, assign_base_scores
from steps.info_guard import annotate_dedupe_policy
from steps.search import search_articles
from steps.telegram_format import build_messages, build_telegram_payload
from steps.telegram_send import send_telegram_messages
from steps.title_dedupe import dedupe_by_title
from steps.top_select import select_top_per_category


def _load_review_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FICC NewsCrawler 파이프라인")
    parser.add_argument("--dry-run", action="store_true", help="텔레그램 전송 없이 메시지 콘솔 출력")
    parser.add_argument("--no-telegram", action="store_true", help="텔레그램 전송 스킵")
    parser.add_argument("--no-excel", action="store_true", help="Excel 저장 스킵")
    parser.add_argument(
        "--from-step",
        type=int,
        default=1,
        choices=range(1, 12),
        metavar="N",
        help="지정 단계부터 실행 (5 이상이면 이전 단계 결과 JSON 로드)",
    )
    parser.add_argument("--profile", choices=("legacy", "improved"), default=None)
    parser.add_argument("--promote", action="store_true", help="같은 날짜의 기존 결과를 이 실행으로 교체")
    return parser.parse_args()


def _skip_rest_day(today: date, reason: str) -> int:
    logs_dir = Path(__file__).resolve().parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    line = (
        f"{datetime.now():%Y-%m-%d %H:%M:%S} | [INFO] "
        f"{today.isoformat()} {reason}: 토/일/공휴일이라 실행하지 않습니다"
    )
    print(line, flush=True)
    with open(logs_dir / f"log_{today.isoformat()}.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")
    return 0


def apply_run_overrides(
    settings: Settings,
    *,
    profile: str | None = None,
    collect_start: str | None = None,
    collect_end: str | None = None,
    search_date: str | None = None,
    results_dir: Path | None = None,
    logs_dir: Path | None = None,
    output_dir: Path | None = None,
    record_search_discovery: bool = False,
) -> Settings:
    updates: dict[str, Any] = {}
    if profile:
        updates["pipeline_profile"] = profile
    if collect_start:
        updates["collect_start_date"] = collect_start
    if collect_end:
        updates["collect_end_date"] = collect_end
    if search_date:
        updates["search_date"] = search_date
    if results_dir is not None:
        updates["results_dir"] = Path(results_dir)
    if logs_dir is not None:
        updates["logs_dir"] = Path(logs_dir)
    if output_dir is not None:
        updates["output_dir"] = Path(output_dir)
    if record_search_discovery:
        updates["record_search_discovery"] = True
    if not updates:
        return settings
    return replace(settings, **updates)


def run_pipeline(
    *,
    dry_run: bool = False,
    no_telegram: bool = False,
    no_excel: bool = False,
    from_step: int = 1,
    profile: str | None = None,
    promote: bool = False,
    collect_start: str | None = None,
    collect_end: str | None = None,
    search_date: str | None = None,
    results_dir: Path | None = None,
    logs_dir: Path | None = None,
    output_dir: Path | None = None,
    record_search_discovery: bool = False,
) -> int:
    today = date.today()
    reason = rest_day_reason(today)
    if reason:
        return _skip_rest_day(today, reason)

    settings = apply_run_overrides(
        load_settings(),
        profile=profile,
        collect_start=collect_start,
        collect_end=collect_end,
        search_date=search_date,
        results_dir=results_dir,
        logs_dir=logs_dir,
        output_dir=output_dir,
        record_search_discovery=record_search_discovery,
    )
    logger = PipelineLogger(settings)
    if settings.pipeline_profile == "improved" and promote:
        logger.info("improved 실행은 날짜 루트로 승격하지 않음")
        promote = False
    kind = "experiment" if no_telegram or dry_run or settings.pipeline_profile == "improved" else "scheduled"
    run = begin_run(settings, kind=kind, force_promote=promote)
    tracker = AIBudgetTracker(settings=settings, logger=logger)

    query_path = settings.config_dir / "query.json"
    category_order = list(load_json_config(query_path).keys())

    logger.info("========== FICC NewsCrawler 파이프라인 시작 ==========")
    logger.info(
        f"수집 발행일 창: {settings.collect_start_date} ~ {settings.collect_end_date} "
        f"(results={settings.search_date})"
    )

    if from_step > 1:
        checkpoint = CHECKPOINT_FILES.get(from_step)
        if not checkpoint:
            logger.error(f"--from-step {from_step} 에 대한 체크포인트가 없습니다")
            return 1
        articles = load_articles(settings, checkpoint, logger)
    else:
        articles = []

    if from_step <= 1:
        search_result = search_articles(settings, logger)
        set_promote_for_search(search_result.status)
        save_json(
            {
                "run_id": run.run_id,
                "status": search_result.status,
                "aborted_reason": search_result.aborted_reason,
                "queries": search_result.diagnostics,
            },
            settings,
            "search_diagnostics.json",
            logger,
        )
        articles = search_result.articles
        if search_result.status == "failed":
            logger.error(f"검색 실패: {search_result.aborted_reason or search_result.status}")
            finish_run("failed")
            return 1
        save_articles(articles, settings, "01_search_raw.json", logger)
        if search_result.status == "partial" and not settings.send_partial_telegram:
            run.notes.append("부분 검색은 텔레그램으로 보내지 않음")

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
        day_dir = results_day_dir(settings)
        body_source = load_articles(settings, "04_article_text_saved.json", logger)

        shadow_articles = None
        if settings.body_dedupe_shadow_enabled:
            shadow_articles = copy.deepcopy(articles)
        body_snapshot = {article.article_id: article.body for article in articles}

        articles = dedupe_by_body(articles, settings, logger, shadow=False)
        dedupe_shadow = annotate_dedupe_policy(articles, settings, body_snapshot)
        if is_improved(settings):
            save_json(dedupe_shadow, settings, "dedupe_policy_shadow.json", logger)
        save_articles(articles, settings, "05_body_deduped.json", logger)

        if shadow_articles is not None:
            shadow_articles = dedupe_by_body(
                shadow_articles, settings, logger, shadow=True
            )
            save_articles(
                shadow_articles, settings, "05_body_dedupe_shadow.json", logger
            )

        previous_dedupe = _load_review_json(day_dir / "dedupe_review.json")
        dedupe_payload = build_dedupe_review(
            date=settings.search_date,
            live_articles=articles,
            shadow_articles=shadow_articles,
            body_articles=body_source,
            previous=previous_dedupe,
        )
        save_json(dedupe_payload, settings, "dedupe_review.json", logger)

        if not no_excel:
            export_excel(articles, category_order, settings, logger)
        else:
            logger.info("[Excel] 스킵 (--no-excel)")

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

        previous_sel = _load_review_json(
            results_day_dir(settings) / "selection_review.json"
        )
        selection_payload = build_selection_review(
            date=settings.search_date,
            scored_articles=articles,
            selected_articles=top_articles,
            category_order=category_order,
            top_n=settings.category_top_n,
            previous=previous_sel,
        )
        save_json(selection_payload, settings, "selection_review.json", logger)

    if from_step <= 10:
        if not top_articles:
            logger.info("선별된 기사가 없어 요약 및 전송을 스킵합니다")
            tracker.save()
            finish_run("complete")
            return 0

        top_articles = summarize_articles(top_articles, settings, logger, tracker)
        save_articles(top_articles, settings, "10_ai_summarized.json", logger)
        tracker.save()

    if from_step <= 11:
        if not top_articles:
            logger.info("선별된 기사가 없어 전송을 스킵합니다")
            finish_run("complete")
            return 0

        send_date = date.today().isoformat()
        deliverable = top_articles
        if is_improved(settings):
            deliverable = [
                article
                for article in top_articles
                if article.summary_status == "ok" and article.ai_summary
            ]
        payload = build_telegram_payload(send_date, deliverable, category_order)
        save_json(payload, settings, "11_telegram_payload.json", logger)

        messages = build_messages(
            send_date,
            deliverable,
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
        elif not no_telegram and not (
            from_step <= 1 and run.search_status == "partial" and not settings.send_partial_telegram
        ):
            send_telegram_messages(messages, settings, logger)
            run.telegram_sent = True
        else:
            logger.info("텔레그램 전송 스킵")

    logger.info("========== 파이프라인 완료 ==========")
    finish_run("complete")
    return 0


def main() -> int:
    args = parse_args()
    try:
        return run_pipeline(
            dry_run=args.dry_run,
            no_telegram=args.no_telegram,
            no_excel=args.no_excel,
            from_step=args.from_step,
            profile=args.profile,
            promote=args.promote,
        )
    except Exception as exc:
        ctx = current_run()
        settings = ctx.settings if ctx is not None else load_settings()
        logger = PipelineLogger(settings)
        logger.error("파이프라인 치명적 오류", exc)
        ctx = current_run()
        if ctx is not None and ctx.pipeline_status == "running":
            finish_run("failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
