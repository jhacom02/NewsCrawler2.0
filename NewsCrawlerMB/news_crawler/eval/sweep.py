"""Threshold sweep for body TF-IDF dedupe (on-demand from 04 checkpoint)."""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from news_crawler.logger import PipelineLogger
from news_crawler.models import Article, count_active
from news_crawler.settings import load_settings, results_day_dir
from news_crawler.steps.body_dedupe import dedupe_by_body
from news_crawler.storage import load_articles


def _count_drops(articles: list[Article], reason: str) -> int:
    return sum(1 for a in articles if a.drop and a.drop_reason == reason)


def sweep_thresholds(
    *,
    settings,
    logger: PipelineLogger,
    articles: list[Article],
    thresholds: list[float],
) -> list[dict]:
    rows: list[dict] = []
    baseline_active = count_active(articles)
    for threshold in thresholds:
        working = copy.deepcopy(articles)
        dedupe_by_body(working, settings, logger, threshold=threshold)
        rows.append(
            {
                "threshold": threshold,
                "input_active": baseline_active,
                "output_active": count_active(working),
                "exact_dropped": _count_drops(working, "body_exact_duplicate"),
                "tfidf_dropped": _count_drops(working, "body_tfidf_duplicate"),
                "low_quality_dropped": _count_drops(
                    working, "body_failed_or_low_quality"
                ),
            }
        )
    return rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Step5 TF-IDF threshold sweep on 04_article_text_saved.json"
    )
    parser.add_argument(
        "--thresholds",
        type=str,
        default="0.80,0.84,0.86,0.88,0.90,0.92",
        help="Comma-separated cosine thresholds",
    )
    parser.add_argument(
        "--date",
        type=str,
        default="",
        help="results/YYYY-MM-DD (default: SEARCH_DATE / today)",
    )
    parser.add_argument(
        "--out",
        type=str,
        default="",
        help="Optional output JSON path (default: results/<date>/dedupe_sweep.json)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    settings = load_settings()
    logger = PipelineLogger(settings)

    if args.date:
        day_dir = Path(settings.results_dir) / args.date
    else:
        day_dir = results_day_dir(settings)

    checkpoint = day_dir / "04_article_text_saved.json"
    if not checkpoint.exists():
        logger.error(f"체크포인트 없음: {checkpoint}")
        return 1

    # Temporarily point load via a patched date if needed
    from dataclasses import replace

    run_settings = settings
    if args.date and args.date != settings.search_date:
        run_settings = replace(settings, search_date=args.date)

    articles = load_articles(run_settings, "04_article_text_saved.json", logger)
    thresholds = [float(x.strip()) for x in args.thresholds.split(",") if x.strip()]
    rows = sweep_thresholds(
        settings=run_settings,
        logger=logger,
        articles=articles,
        thresholds=thresholds,
    )

    out_path = Path(args.out) if args.out else day_dir / "dedupe_sweep.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "date": run_settings.search_date,
        "source": "04_article_text_saved.json",
        "rows": rows,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    logger.info(f"sweep 저장: {out_path}")
    for row in rows:
        logger.info(
            f"  t={row['threshold']:.2f} active={row['output_active']} "
            f"tfidf_drop={row['tfidf_dropped']} exact_drop={row['exact_dropped']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
