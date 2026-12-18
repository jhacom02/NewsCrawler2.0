from __future__ import annotations

import argparse
import csv
import gc
import json
import random
import sys
import tracemalloc
from collections import Counter, defaultdict, deque
from dataclasses import replace
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.logger import PipelineLogger
from common.models import Article
from common.priority import load_priority_press, pick_representative
from common.settings import load_settings
from steps.ai_sort import sort_articles_by_ai
from steps.ai_summary import summarize_articles
from steps.body_dedupe import UnionFind, dedupe_by_body, normalize_body_for_dedupe
from steps.body_text import normalize_body_shadow
from steps.info_guard import annotate_dedupe_policy, pick_shadow_representative
from steps.scoring import apply_bonus_and_resort, assign_base_scores
from steps.top_select import select_top_per_category

BODY_REASONS = {
    "body_exact_duplicate",
    "body_tfidf_duplicate",
    "body_failed_or_low_quality",
}
COMPARE_FIELDS = [
    "date",
    "experiment",
    "input_articles",
    "valid_bodies",
    "exact_dropped",
    "tfidf_dropped",
    "candidate_pairs",
    "duplicate_groups",
    "group_size_histogram",
    "representative_changes",
    "extra_dropped_vs_d0",
    "extra_kept_vs_d0",
    "info_guard_candidates",
    "elapsed_sec",
    "peak_memory_bytes",
    "stored05_mismatch",
    "status",
    "note",
]
CHANGED_FIELDS = [
    "date",
    "experiment",
    "article_id",
    "title",
    "press",
    "change",
    "drop_reason",
    "representative_id",
    "similarity",
    "similarity_status",
    "group_ids",
    "body_excerpt",
]
GUARD_FIELDS = [
    "date",
    "article_id",
    "representative_id",
    "title",
    "evidence",
    "algorithm_drop",
    "human_label",
    "note",
]
LABEL_FIELDS = [
    "scope",
    "labeled_pairs",
    "live_duplicate",
    "live_not_duplicate",
    "shadow_band_duplicate",
    "shadow_band_not_duplicate",
    "precision",
    "precision_status",
    "recall",
    "recall_status",
    "f1",
    "note",
]
PAIR_FIELDS = [
    "date",
    "source",
    "candidate_id",
    "representative_id",
    "human_label",
    "stored_score",
    "similarity_status",
    "judgment",
    "note",
]


class SilentLogger(PipelineLogger):
    def _write(self, message: str) -> None:
        return


def _assert_tmp(path: Path) -> Path:
    resolved = path.resolve()
    tmp = (ROOT / "tmp").resolve()
    if resolved != tmp and tmp not in resolved.parents:
        raise SystemExit(f"결과는 tmp/ 아래에만 저장합니다: {resolved}")
    for name in ("output_json", "logs", "output_excel"):
        banned = (ROOT / name).resolve()
        if resolved == banned or banned in resolved.parents:
            raise SystemExit(f"운영 경로에는 쓰지 않습니다: {resolved}")
    return resolved


def _clone(articles: list[Article]) -> list[Article]:
    return [Article.from_dict(article.to_dict()) for article in articles]


def _histogram(groups: list[dict]) -> str:
    counts = Counter(len(group["member_ids"]) for group in groups)
    return ";".join(f"{size}:{counts[size]}" for size in sorted(counts))


def _rep_map(groups: list[dict]) -> dict[frozenset[str], str]:
    return {frozenset(group["member_ids"]): group["representative_id"] for group in groups}


def _rep_changes(left: list[dict], right: list[dict]) -> int:
    base = _rep_map(left)
    other = _rep_map(right)
    return sum(1 for key in base.keys() & other.keys() if base[key] != other[key])


def _body_ids(articles: list[Article]) -> set[str]:
    return {article.article_id for article in articles if article.drop_reason in BODY_REASONS}


def _reason_map(articles: list[Article]) -> dict[str, str]:
    return {
        article.article_id: article.drop_reason or ""
        for article in articles
        if article.drop_reason in BODY_REASONS
    }


def _excerpt(body: str | None) -> str:
    text = (body or "").replace("\n", " ").strip()
    if len(text) <= 400:
        return text
    return text[:400] + "..."


def _shadow_picker(articles: list[Article], priority: dict[str, int]) -> Article:
    return pick_shadow_representative(articles, priority, None)


def _regroup(groups: list[dict], by_id: dict[str, Article], priority: dict[str, int]) -> list[dict]:
    regrouped: list[dict] = []
    for group in groups:
        members = [by_id[item_id] for item_id in group["member_ids"]]
        representative = _shadow_picker(members, priority)
        known = {
            (edge["left_id"], edge["right_id"]): edge
            for edge in group["edges"]
        }
        edges = []
        for member in members:
            if member.article_id == representative.article_id:
                continue
            previous = known.get((member.article_id, group["representative_id"]))
            edges.append(
                {
                    "left_id": member.article_id,
                    "right_id": representative.article_id,
                    "similarity": None if previous is None else previous.get("similarity"),
                    "status": "uncomputed" if previous is None else previous.get("status"),
                }
            )
        regrouped.append(
            {
                "stage": group["stage"],
                "category": group["category"],
                "member_ids": list(group["member_ids"]),
                "representative_id": representative.article_id,
                "edges": edges,
            }
        )
    return regrouped


def _ids_from_groups(groups: list[dict]) -> set[str]:
    dropped: set[str] = set()
    for group in groups:
        for item_id in group["member_ids"]:
            if item_id != group["representative_id"]:
                dropped.add(item_id)
    return dropped


def _threshold_groups(
    working: list[Article],
    trace: dict,
    priority: dict[str, int],
    threshold: float,
) -> list[dict]:
    exact = [group for group in trace["groups"] if group["stage"] == "exact"]
    inputs: dict[str, list[Article]] = defaultdict(list)
    for article in working:
        if article.drop_reason in {None, "body_tfidf_duplicate"} or (
            not article.drop and article.drop_reason not in BODY_REASONS
        ):
            if article.drop_reason == "body_failed_or_low_quality":
                continue
            if article.drop_reason == "body_exact_duplicate":
                continue
            if article.drop and article.drop_reason not in {None, "body_tfidf_duplicate"}:
                continue
            inputs[article.category].append(article)
    grouped: list[dict] = list(exact)
    for category, members in inputs.items():
        index = {article.article_id: pos for pos, article in enumerate(members)}
        union = UnionFind(len(members))
        for pair in trace["scored_pairs"]:
            if pair["category"] != category or pair["similarity"] < threshold:
                continue
            left = index.get(pair["left_id"])
            right = index.get(pair["right_id"])
            if left is None or right is None:
                continue
            union.union(left, right)
        components: dict[int, list[Article]] = defaultdict(list)
        for pos, article in enumerate(members):
            components[union.find(pos)].append(article)
        for component in components.values():
            if len(component) < 2:
                continue
            representative = pick_representative(component, priority)
            edges = []
            scored = {
                (pair["left_id"], pair["right_id"]): pair["similarity"]
                for pair in trace["scored_pairs"]
                if pair["category"] == category
            }
            for article in component:
                if article.article_id == representative.article_id:
                    continue
                left, right = article.article_id, representative.article_id
                similarity = scored.get((left, right), scored.get((right, left)))
                edges.append(
                    {
                        "left_id": left,
                        "right_id": right,
                        "similarity": similarity,
                        "status": "computed" if similarity is not None else "uncomputed",
                    }
                )
            grouped.append(
                {
                    "stage": "tfidf",
                    "category": category,
                    "member_ids": [article.article_id for article in component],
                    "representative_id": representative.article_id,
                    "edges": edges,
                }
            )
    return grouped


def _row(
    *,
    date: str,
    experiment: str,
    groups: list[dict],
    dropped: set[str],
    d0_dropped: set[str],
    valid_bodies: int,
    input_articles: int,
    candidate_pairs: int,
    elapsed: float,
    peak: int | str,
    mismatch: str,
    info_guard: int,
    representative_changes: int,
    note: str,
) -> dict[str, object]:
    exact_dropped = sum(
        len(group["member_ids"]) - 1 for group in groups if group["stage"] == "exact"
    )
    tfidf_dropped = sum(
        len(group["member_ids"]) - 1 for group in groups if group["stage"] == "tfidf"
    )
    return {
        "date": date,
        "experiment": experiment,
        "input_articles": input_articles,
        "valid_bodies": valid_bodies,
        "exact_dropped": exact_dropped,
        "tfidf_dropped": tfidf_dropped,
        "candidate_pairs": candidate_pairs,
        "duplicate_groups": sum(1 for group in groups if len(group["member_ids"]) > 1),
        "group_size_histogram": _histogram(groups),
        "representative_changes": representative_changes,
        "extra_dropped_vs_d0": len(dropped - d0_dropped),
        "extra_kept_vs_d0": len(d0_dropped - dropped),
        "info_guard_candidates": info_guard,
        "elapsed_sec": round(elapsed, 3),
        "peak_memory_bytes": peak,
        "stored05_mismatch": mismatch,
        "status": "OFFLINE_VERIFIED",
        "note": note,
    }


def _changed_rows(
    date: str,
    experiment: str,
    originals: list[Article],
    d0_dropped: set[str],
    dropped: set[str],
    groups: list[dict],
) -> list[dict[str, str]]:
    by_id = {article.article_id: article for article in originals}
    group_of: dict[str, dict] = {}
    for group in groups:
        for item_id in group["member_ids"]:
            group_of[item_id] = group
    rows = []
    for item_id in sorted(dropped.symmetric_difference(d0_dropped)):
        article = by_id[item_id]
        group = group_of.get(item_id, {})
        edge = next(
            (item for item in group.get("edges", []) if item["left_id"] == item_id),
            None,
        )
        rows.append(
            {
                "date": date,
                "experiment": experiment,
                "article_id": item_id,
                "title": article.title,
                "press": article.press,
                "change": "extra_dropped" if item_id in dropped else "extra_kept",
                "drop_reason": "",
                "representative_id": group.get("representative_id", ""),
                "similarity": "" if edge is None or edge.get("similarity") is None else f"{edge['similarity']:.4f}",
                "similarity_status": "" if edge is None else str(edge.get("status") or ""),
                "group_ids": " ".join(group.get("member_ids", [])),
                "body_excerpt": _excerpt(article.body),
            }
        )
    return rows


def _guard_rows(
    date: str,
    articles: list[Article],
    labels: dict[tuple[str, str], str],
) -> list[dict[str, str]]:
    rows = []
    for article in articles:
        if not article.info_guard_candidate:
            continue
        rows.append(
            {
                "date": date,
                "article_id": article.article_id,
                "representative_id": article.duplicate_of or "",
                "title": article.title,
                "evidence": article.info_guard_evidence,
                "algorithm_drop": "true" if article.drop else "false",
                "human_label": labels.get((date, article.article_id), ""),
                "note": "탐지 drop은 유지. 보존 후보는 Shadow.",
            }
        )
    return rows


def _load_articles(path: Path) -> list[Article]:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    return [Article.from_dict(item) for item in data]


def _label_index(results: Path) -> dict[tuple[str, str], str]:
    found: dict[tuple[str, str], str] = {}
    for day in results.iterdir():
        path = day / "dedupe_review.json"
        if not day.is_dir() or not path.exists():
            continue
        with open(path, "r", encoding="utf-8") as handle:
            review = json.load(handle)
        for item in review.get("items") or []:
            label = str(item.get("human_label") or "")
            if not label:
                continue
            candidate = str((item.get("candidate") or {}).get("article_id") or "")
            found[(day.name, candidate)] = label
    return found


def _write_labels(results: Path, out: Path) -> None:
    live_dup = live_not = shadow_dup = shadow_not = 0
    direct = stored_zero = 0
    pair_rows = []
    for day in sorted(path for path in results.iterdir() if path.is_dir()):
        path = day / "dedupe_review.json"
        if not path.exists():
            continue
        with open(path, "r", encoding="utf-8") as handle:
            review = json.load(handle)
        for item in review.get("items") or []:
            label = str(item.get("human_label") or "")
            if label not in {"duplicate", "not_duplicate"}:
                continue
            source = str(item.get("source") or "")
            score = item.get("body_tfidf_score")
            if source == "live_drop" and label == "duplicate":
                live_dup += 1
            elif source == "live_drop" and label == "not_duplicate":
                live_not += 1
            elif source == "shadow_only" and label == "duplicate":
                shadow_dup += 1
            elif source == "shadow_only" and label == "not_duplicate":
                shadow_not += 1
            if score in (0, 0.0):
                stored_zero += 1
                status = "stored_zero"
                judgment = "cluster_or_uncomputed"
            else:
                direct += 1
                status = "computed"
                judgment = "direct_pair"
            pair_rows.append(
                {
                    "date": day.name,
                    "source": source,
                    "candidate_id": (item.get("candidate") or {}).get("article_id", ""),
                    "representative_id": (item.get("representative") or {}).get("article_id", ""),
                    "human_label": label,
                    "stored_score": "" if score is None else score,
                    "similarity_status": status,
                    "judgment": judgment,
                    "note": "저장값 0은 계산된 0과 미계산 전이를 구분하지 않는다. 원본은 수정하지 않음.",
                }
            )
    labeled = live_dup + live_not + shadow_dup + shadow_not
    precision_den = live_dup + live_not
    with open(out / "dedupe_human_label_metrics.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LABEL_FIELDS)
        writer.writeheader()
        writer.writerow(
            {
                "scope": "live_drop_labeled_pairs",
                "labeled_pairs": labeled,
                "live_duplicate": live_dup,
                "live_not_duplicate": live_not,
                "shadow_band_duplicate": shadow_dup,
                "shadow_band_not_duplicate": shadow_not,
                "precision": "" if precision_den == 0 else f"{live_dup / precision_den:.4f}",
                "precision_status": "OFFLINE_VERIFIED" if precision_den else "NA",
                "recall": "NA",
                "recall_status": "NA",
                "f1": "NA",
                "note": (
                    "Precision 분모는 live_drop으로 제시되고 사람이 판정한 쌍만이다. "
                    "shadow_only는 0.84 대역의 편향 표본이라 모집단 Recall과 F1은 NA. "
                    f"직접 계산 점수 {direct}쌍, 저장값 0 {stored_zero}쌍."
                ),
            }
        )
    with open(out / "dedupe_pair_cluster_review.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PAIR_FIELDS)
        writer.writeheader()
        writer.writerows(pair_rows)


def _offline_usage(results: Path, out: Path) -> None:
    calls = tokens = prompt = completion = 0
    peak = 0
    days = 0
    for day in results.iterdir():
        path = day / "ai_usage.json"
        if not day.is_dir() or not path.exists():
            continue
        with open(path, "r", encoding="utf-8") as handle:
            usage = json.load(handle)
        days += 1
        calls += int(usage.get("total_ai_calls") or 0)
        prompt += int(usage.get("total_prompt_tokens") or 0)
        completion += int(usage.get("total_completion_tokens") or 0)
        total = int(usage.get("total_tokens") or 0)
        tokens += total
        peak = max(peak, total)
    with open(out / "ai_budget_comparison.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["status", "days", "calls", "prompt_tokens", "completion_tokens", "total_tokens", "max_day_tokens", "note"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "status": "OFFLINE_VERIFIED",
                "days": days,
                "calls": calls,
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "total_tokens": tokens,
                "max_day_tokens": peak,
                "note": "저장된 ai_usage.json 합계. improved 모델 비용은 NOT_RUN.",
            }
        )
        writer.writerow(
            {
                "status": "NOT_RUN",
                "days": "",
                "calls": "",
                "prompt_tokens": "",
                "completion_tokens": "",
                "total_tokens": "",
                "max_day_tokens": "",
                "note": "legacy/improved 동일 후보의 실모델 비교는 호출하지 않음.",
            }
        )


def replay(output_dir: Path, dates: set[str] | None) -> int:
    output_dir = _assert_tmp(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    settings = load_settings()
    logger = SilentLogger(replace(settings, logs_dir=output_dir / "_logs", search_date="replay"))
    priority = load_priority_press(settings)
    results = settings.results_dir
    labels = _label_index(results)
    compare_path = output_dir / "dedupe_algorithm_comparison.csv"
    changed_path = output_dir / "dedupe_changed_cases.csv"
    guard_path = output_dir / "dedupe_information_retention.csv"
    excluded: list[dict[str, str]] = []
    stamps: dict[str, int] = {}
    with (
        open(compare_path, "w", encoding="utf-8", newline="") as compare_handle,
        open(changed_path, "w", encoding="utf-8", newline="") as changed_handle,
        open(guard_path, "w", encoding="utf-8", newline="") as guard_handle,
    ):
        compare_writer = csv.DictWriter(compare_handle, fieldnames=COMPARE_FIELDS)
        changed_writer = csv.DictWriter(changed_handle, fieldnames=CHANGED_FIELDS)
        guard_writer = csv.DictWriter(guard_handle, fieldnames=GUARD_FIELDS)
        compare_writer.writeheader()
        changed_writer.writeheader()
        guard_writer.writeheader()
        day_dirs = sorted(path for path in results.iterdir() if path.is_dir() and len(path.name) == 10)
        for day in day_dirs:
            if dates and day.name not in dates:
                continue
            source = day / "04_article_text_saved.json"
            stored = day / "05_body_deduped.json"
            if not source.exists():
                excluded.append({"date": day.name, "reason": "04_article_text_saved.json 없음"})
                continue
            stamps[str(source)] = source.stat().st_mtime_ns
            if stored.exists():
                stamps[str(stored)] = stored.stat().st_mtime_ns
            try:
                originals = _load_articles(source)
                stored_articles = _load_articles(stored) if stored.exists() else []
            except (OSError, json.JSONDecodeError) as exc:
                excluded.append({"date": day.name, "reason": type(exc).__name__})
                continue
            tracemalloc.start()
            started = tracemalloc.get_traced_memory()[0]
            by_id = {article.article_id: article for article in originals}
            d0_trace: dict = {}
            d0 = _clone(originals)
            dedupe_by_body(d0, settings, logger, trace=d0_trace)
            d1_trace: dict = {}
            d1 = _clone(originals)
            dedupe_by_body(d1, settings, logger, normalizer=normalize_body_shadow, trace=d1_trace)
            d0_groups = list(d0_trace["groups"])
            d1_groups = list(d1_trace["groups"])
            d2_groups = _regroup(d1_groups, by_id, priority)
            d0_dropped = _body_ids(d0)
            d1_invalid = {
                article.article_id
                for article in d1
                if article.drop_reason == "body_failed_or_low_quality"
            }
            d1_dropped = _body_ids(d1)
            d2_dropped = d1_invalid | _ids_from_groups(d2_groups)
            guard_input = _clone(originals)
            rep_of = {
                item_id: group["representative_id"]
                for group in d2_groups
                for item_id in group["member_ids"]
                if item_id != group["representative_id"]
            }
            for article in guard_input:
                if article.article_id in d2_dropped and article.article_id in rep_of:
                    article.drop = True
                    article.duplicate_of = rep_of[article.article_id]
                    article.drop_reason = "body_tfidf_duplicate"
            snapshot = {article.article_id: article.body for article in originals}
            annotate_dedupe_policy(
                guard_input,
                replace(settings, pipeline_profile="improved"),
                snapshot,
            )
            for article in guard_input:
                if article.article_id in d2_dropped and article.article_id in rep_of and not article.drop:
                    raise RuntimeError("정보 보호가 탐지 drop을 되돌렸습니다")
            s084_groups = _threshold_groups(d0, d0_trace, priority, settings.body_dedupe_shadow_threshold)
            s084_dropped = {
                article.article_id
                for article in d0
                if article.drop_reason == "body_failed_or_low_quality"
            } | _ids_from_groups(s084_groups)
            stored_map = _reason_map(stored_articles)
            replay_map = _reason_map(d0)
            mismatch = str(sum(1 for key in set(stored_map) | set(replay_map) if stored_map.get(key) != replay_map.get(key)))
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            del started
            common = {
                "input_articles": len(originals),
                "valid_bodies": d0_trace["valid_bodies"],
                "candidate_pairs": d0_trace["candidate_pairs"],
                "peak": peak,
                "mismatch": mismatch if stored_articles else "NA",
            }
            rep_changes = {
                "D0": 0,
                "D1": _rep_changes(d0_groups, d1_groups),
                "D2": _rep_changes(d1_groups, d2_groups),
                "D3": 0,
                "S084": _rep_changes(d0_groups, s084_groups),
            }
            variants = [
                ("D0", d0_groups, d0_dropped, d0_trace["elapsed_sec"], 0, "기존 정규화·0.88·기존 대표"),
                ("D1", d1_groups, d1_dropped, d1_trace["elapsed_sec"], 0, "Shadow 정규화만. 임계값과 대표 선정은 D0와 같음"),
                ("D2", d2_groups, d2_dropped, 0.0, 0, "D1 군집에 Shadow 대표 선정만 변경. representative_changes는 D1 대비"),
                ("D3", d2_groups, d2_dropped, 0.0, sum(1 for article in guard_input if article.info_guard_candidate), "D2 탐지 유지. 추가 수치가 있으면 보존 후보"),
                ("S084", s084_groups, s084_dropped, 0.0, 0, "D0와 같은 정규화·top-k. 임계값만 0.84. D1~D3와 별도"),
            ]
            for name, groups, dropped, elapsed, guards, note in variants:
                compare_writer.writerow(
                    _row(
                        date=day.name,
                        experiment=name,
                        groups=groups,
                        dropped=dropped,
                        d0_dropped=d0_dropped,
                        valid_bodies=common["valid_bodies"] if name == "D0" else d1_trace["valid_bodies"] if name in {"D1", "D2", "D3"} else common["valid_bodies"],
                        input_articles=common["input_articles"],
                        candidate_pairs=d1_trace["candidate_pairs"] if name in {"D1", "D2", "D3"} else common["candidate_pairs"],
                        elapsed=elapsed,
                        peak=common["peak"] if name == "D0" else "",
                        mismatch=common["mismatch"] if name == "D0" else "",
                        info_guard=guards,
                        representative_changes=rep_changes[name],
                        note=note,
                    )
                )
                if name in {"D1", "D2", "S084"}:
                    changed_writer.writerows(
                        _changed_rows(day.name, name, originals, d0_dropped, dropped, groups)
                    )
            guard_writer.writerows(_guard_rows(day.name, guard_input, labels))
            print(
                f"{day.name} D0 drop {len(d0_dropped)} D1 {len(d1_dropped)} "
                f"D2 {len(d2_dropped)} guard {sum(1 for article in guard_input if article.info_guard_candidate)} "
                f"stored_mismatch {common['mismatch']}",
                flush=True,
            )
            del originals, d0, d1, guard_input, d0_trace, d1_trace
            gc.collect()
    moved = [path for path, stamp in stamps.items() if Path(path).stat().st_mtime_ns != stamp]
    manifest = {
        "status": "OFFLINE_VERIFIED",
        "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "results_dir": str(results),
        "thresholds": {
            "title_sequence": settings.title_sequence_threshold,
            "title_jaccard": settings.title_jaccard_threshold,
            "body_cosine": settings.body_tfidf_cosine_threshold,
            "body_shadow": settings.body_dedupe_shadow_threshold,
            "neighbors": settings.body_nearest_neighbors,
            "ngram": [settings.body_tfidf_ngram_min, settings.body_tfidf_ngram_max],
            "analyzer": settings.body_tfidf_analyzer,
            "min_df": settings.body_tfidf_min_df,
            "max_features_setting": settings.body_tfidf_max_features,
            "min_body_length": settings.min_body_length_for_dedupe,
            "profile": settings.pipeline_profile,
        },
        "excluded": excluded,
        "operational_files_changed": moved,
        "live_api": "NOT_RUN",
        "note": "04를 메모리로만 복사해 재실행했다. drop과 drop_reason 파일은 쓰지 않았다.",
    }
    with open(output_dir / "replay_manifest.json", "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    _write_labels(results, output_dir)
    _offline_usage(results, output_dir)
    print(output_dir)
    return 0


def estimate_model_plan(sample_size: int, budget_tokens: int, max_calls: int) -> dict[str, int]:
    sort_tokens = 500 + sample_size * 400 + 2500
    summary_tokens = sample_size * 700
    per_profile_tokens = sort_tokens + summary_tokens
    per_profile_calls = 1 + sample_size
    return {
        "sample_size": sample_size,
        "per_profile_tokens": per_profile_tokens,
        "per_profile_calls": per_profile_calls,
        "overall_tokens": per_profile_tokens * 2,
        "overall_calls": per_profile_calls * 2,
        "budget_tokens": budget_tokens,
        "max_calls": max_calls,
    }


def _usable_body(article: Article) -> bool:
    body = article.body or ""
    return bool(body) and body not in {"low quality", "failed"} and not body.startswith("failed:") and len(body) >= 300


def load_model_sample(settings, sample_size: int) -> tuple[list[Article], dict]:
    results = settings.results_dir
    by_category: dict[str, list[tuple[str, str]]] = defaultdict(list)
    labeled = 0
    for day in sorted(path for path in results.iterdir() if path.is_dir()):
        path = day / "selection_review.json"
        if not path.exists():
            continue
        with open(path, "r", encoding="utf-8") as handle:
            review = json.load(handle)
        for category in review.get("categories") or []:
            name = str(category.get("category") or "")
            for row in category.get("selected") or []:
                if str(row.get("human_label") or "") != "important":
                    continue
                labeled += 1
                by_category[name].append((day.name, str(row.get("article_id") or "")))
    chosen_category = ""
    chosen: list[Article] = []
    for category, pairs in sorted(by_category.items(), key=lambda item: len(item[1]), reverse=True):
        found: list[Article] = []
        seen: set[tuple[str, str]] = set()
        for day_name, article_id in pairs:
            if (day_name, article_id) in seen:
                continue
            seen.add((day_name, article_id))
            source = results / day_name / "04_article_text_saved.json"
            if not source.exists():
                continue
            with open(source, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            match = next((item for item in payload if item.get("article_id") == article_id), None)
            if match is None:
                continue
            article = Article.from_dict(match)
            if not _usable_body(article):
                continue
            article.drop = False
            article.drop_reason = None
            if not article.body_status:
                article.body_status = "full"
            article.category = category or article.category
            found.append(article)
            if len(found) >= sample_size:
                break
        if len(found) >= 2:
            chosen_category = category
            chosen = found[:sample_size]
            break
    note = {
        "important_labels": labeled,
        "sample_size": len(chosen),
        "category": chosen_category,
        "precision": "NA",
        "recall": "NA",
        "note": "important 외 부정 라벨이 없어 Precision과 Recall은 NA.",
    }
    return chosen, note


def _mark_budget(articles: list[Article]) -> None:
    for article in articles:
        article.suitability = "not_evaluated"
        article.evaluation_status = "not_evaluated"
        article.evaluation_reason = "budget"


def run_profile(articles: list[Article], settings, budget_tokens: int, max_calls: int) -> dict:
    from steps.ai_client import AIBudgetTracker

    local = replace(
        settings,
        max_daily_ai_total_tokens=budget_tokens,
        max_daily_ai_calls=max_calls,
        max_body_chars_for_ai=1500,
        openai_min_interval_sec=0,
        openai_max_retries=1,
        logs_dir=settings.logs_dir,
        results_dir=settings.results_dir,
    )
    logger = SilentLogger(local)
    tracker = AIBudgetTracker(local, logger)
    working = _clone(articles)
    estimated_sort = 500 + len(working) * 400
    if not tracker.can_reserve(estimated_sort, local.ai_summary_token_reserve):
        _mark_budget(working)
        return {
            "articles": working,
            "calls": 0,
            "tokens": 0,
            "unevaluated": len(working),
            "skipped": "budget",
            "settings": local,
            "logger": logger,
        }
    sort_articles_by_ai(working, local, logger, tracker)
    assign_base_scores(working, local, logger)
    apply_bonus_and_resort(working, local, logger)
    return {
        "articles": working,
        "calls": tracker.total_ai_calls,
        "tokens": tracker.total_tokens,
        "unevaluated": sum(1 for article in working if (article.evaluation_status or article.suitability) == "not_evaluated"),
        "skipped": "",
        "tracker": tracker,
        "settings": local,
        "logger": logger,
    }


def run_model_comparison(
    settings,
    out: Path,
    *,
    sample_size: int,
    budget_tokens: int,
    max_calls: int,
    articles: list[Article] | None = None,
    sample_note: dict | None = None,
) -> int:
    out.mkdir(parents=True, exist_ok=True)
    if articles is None:
        articles, sample_note = load_model_sample(settings, sample_size)
    if len(articles) < 2:
        print("비교할 본문이 있는 표본이 2건 미만입니다.")
        return 1
    profiles = {}
    for profile in ("legacy", "improved"):
        local_settings = replace(
            settings,
            pipeline_profile=profile,
            logs_dir=out / "_logs",
            results_dir=out / profile,
            search_date="model-benchmark",
        )
        profiles[profile] = run_profile(articles, local_settings, budget_tokens, max_calls)
        result = profiles[profile]
        if result.get("skipped") != "budget":
            order = ["금리", "크레딧", "외환", "원자재", "대체자산", "한국 매크로", "금융권 AI"]
            selected = select_top_per_category(result["articles"], order, result["settings"], result["logger"])
            summarize_articles(result["articles"], result["settings"], result["logger"], result["tracker"])
            result["selected_ids"] = [article.article_id for article in selected]
            result["calls"] = result["tracker"].total_ai_calls
            result["tokens"] = result["tracker"].total_tokens
            result["tracker"].save()
        else:
            result["selected_ids"] = []
    sides = ["A", "B"]
    order = ["legacy", "improved"]
    if random.Random(20261218).randrange(2):
        order = ["improved", "legacy"]
    mapping = {"A": order[0], "B": order[1]}
    by_side = {side: profiles[mapping[side]] for side in sides}
    with open(out / "blind_review.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["item_id", "title", "body_excerpt", "side_a_summary", "side_b_summary", "side_a_selected", "side_b_selected"],
        )
        writer.writeheader()
        for article in articles:
            row = {
                "item_id": article.article_id,
                "title": article.title,
                "body_excerpt": _excerpt(article.body),
                "side_a_selected": article.article_id in by_side["A"]["selected_ids"],
                "side_b_selected": article.article_id in by_side["B"]["selected_ids"],
            }
            for side in sides:
                matched = next(item for item in by_side[side]["articles"] if item.article_id == article.article_id)
                row[f"side_{side.lower()}_summary"] = " / ".join(matched.ai_summary)
            writer.writerow(row)
    improved_side = next(side for side, profile in mapping.items() if profile == "improved")
    improved_articles = by_side[improved_side]["articles"]
    with open(out / "threshold_reuse.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["side", "threshold", "item_id", "importance_score", "selected"])
        writer.writeheader()
        order = ["금리", "크레딧", "외환", "원자재", "대체자산", "한국 매크로", "금융권 AI"]
        for threshold in (55, 65, 75):
            local = replace(by_side[improved_side]["settings"], importance_min_score=threshold)
            clones = _clone(improved_articles)
            picked = select_top_per_category(clones, order, local, SilentLogger(local))
            picked_ids = {article.article_id for article in picked}
            for article in clones:
                writer.writerow(
                    {
                        "side": improved_side,
                        "threshold": threshold,
                        "item_id": article.article_id,
                        "importance_score": article.importance_score if article.importance_score is not None else "",
                        "selected": article.article_id in picked_ids,
                    }
                )
    with open(out / "blind_key.json", "w", encoding="utf-8") as handle:
        json.dump({"sides": mapping, "sample": sample_note or {}, "open_after_review": True}, handle, ensure_ascii=False, indent=2)
    with open(out / "budget_report.json", "w", encoding="utf-8") as handle:
        json.dump(
            {
                "per_profile_budget_tokens": budget_tokens,
                "per_profile_max_calls": max_calls,
                "overall_token_ceiling": budget_tokens * 2,
                "usage": {name: {"calls": result["calls"], "tokens": result["tokens"], "unevaluated": result["unevaluated"], "skipped": result["skipped"]} for name, result in profiles.items()},
                "operational_limit_unchanged": 100000,
            },
            handle,
            ensure_ascii=False,
            indent=2,
        )
    print(out)
    return 0


def explain_dedupe(settings, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    changed = ROOT / "tmp" / "replay" / "full" / "dedupe_changed_cases.csv"
    if not changed.exists():
        print("기존 replay 결과가 없습니다.")
        return 1
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    with open(changed, "r", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["experiment"] == "D1":
                grouped[row["date"]].append(row)
    counts = Counter()
    minimum = settings.min_body_length_for_dedupe
    for day, rows in grouped.items():
        source = settings.results_dir / day / "04_article_text_saved.json"
        if not source.exists():
            continue
        with open(source, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        by_id = {item["article_id"]: item for item in payload}
        for row in rows:
            item = by_id.get(row["article_id"]) or {}
            body = str(item.get("body") or "")
            legacy_ok = len(normalize_body_for_dedupe(body)) >= minimum
            shadow_ok = len(normalize_body_shadow(body)) >= minimum
            if row["change"] == "extra_dropped" and legacy_ok and not shadow_ok:
                counts["normalization_short_dropped"] += 1
            elif row["change"] == "extra_dropped" and legacy_ok and shadow_ok:
                counts["detection_extra_dropped"] += 1
            elif row["change"] == "extra_kept" and (not legacy_ok) and shadow_ok:
                counts["normalization_recovered"] += 1
            elif row["change"] == "extra_kept" and legacy_ok and shadow_ok:
                counts["detection_extra_kept"] += 1
            else:
                counts[f"other_{row['change']}"] += 1
    false_rows = []
    for day in sorted(path for path in settings.results_dir.iterdir() if path.is_dir()):
        review_path = day / "dedupe_review.json"
        if not review_path.exists():
            continue
        with open(review_path, "r", encoding="utf-8") as handle:
            review = json.load(handle)
        targets = [
            item
            for item in review.get("items") or []
            if item.get("source") == "live_drop" and item.get("human_label") == "not_duplicate"
        ]
        if not targets:
            continue
        originals = _load_articles(day / "04_article_text_saved.json")
        trace: dict = {}
        dedupe_by_body(_clone(originals), settings, SilentLogger(replace(settings, logs_dir=out / "_logs")), trace=trace)
        scored = {
            (pair["left_id"], pair["right_id"]): pair["similarity"]
            for pair in trace["scored_pairs"]
        }
        graph: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for (left, right), similarity in scored.items():
            if similarity >= settings.body_tfidf_cosine_threshold:
                graph[left].append((right, similarity))
                graph[right].append((left, similarity))
        by_id = {article.article_id: article for article in originals}
        for item in targets:
            candidate = str((item.get("candidate") or {}).get("article_id") or "")
            representative = str((item.get("representative") or {}).get("article_id") or "")
            direct = scored.get((candidate, representative), scored.get((representative, candidate)))
            path = _path(graph, candidate, representative)
            article = by_id.get(candidate)
            rep = by_id.get(representative)
            false_rows.append(
                {
                    "date": day.name,
                    "candidate_id": candidate,
                    "representative_id": representative,
                    "candidate_title": "" if article is None else article.title,
                    "representative_title": "" if rep is None else rep.title,
                    "stored_score": item.get("body_tfidf_score"),
                    "direct_similarity": "" if direct is None else round(direct, 4),
                    "direct_status": "computed" if direct is not None else "uncomputed",
                    "path": " > ".join(path),
                    "candidate_excerpt": "" if article is None else _excerpt(article.body),
                    "representative_excerpt": "" if rep is None else _excerpt(rep.body),
                    "human_label": "not_duplicate",
                    "info_guard_label": "",
                }
            )
    with open(out / "normalization_vs_detection.json", "w", encoding="utf-8") as handle:
        json.dump({"min_body_length": minimum, "counts": counts, "d1_not_applied": True}, handle, ensure_ascii=False, indent=2)
    with open(out / "false_positive_paths.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(false_rows[0].keys()) if false_rows else ["date"])
        writer.writeheader()
        writer.writerows(false_rows)
    print(out)
    return 0


def _path(graph: dict[str, list[tuple[str, float]]], start: str, goal: str) -> list[str]:
    if start == goal:
        return [start]
    seen = {start}
    queue = deque([(start, [start])])
    while queue:
        node, trail = queue.popleft()
        for nxt, _similarity in graph.get(node, []):
            if nxt in seen:
                continue
            seen.add(nxt)
            extended = trail + [nxt]
            if nxt == goal:
                return extended
            queue.append((nxt, extended))
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="저장본 기준 중복 제거 비교. 기본 실행은 외부 API를 호출하지 않는다.")
    parser.add_argument("--output-dir", default="")
    parser.add_argument("--dates", default="")
    parser.add_argument("--live-model", action="store_true")
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument("--explain-dedupe", action="store_true")
    parser.add_argument("--sample-size", type=int, default=4)
    parser.add_argument("--budget-tokens", type=int, default=12000)
    parser.add_argument("--max-calls", type=int, default=8)
    args = parser.parse_args(argv)
    if args.explain_dedupe:
        output = Path(args.output_dir) if args.output_dir else ROOT / "tmp" / "dedupe_explain"
        if not output.is_absolute():
            output = ROOT / output
        return explain_dedupe(load_settings(), _assert_tmp(output))
    if args.live_model:
        plan = estimate_model_plan(args.sample_size, args.budget_tokens, args.max_calls)
        print(
            f"표본 {plan['sample_size']}건. 프로필당 호출 최대 {args.max_calls}, 토큰 예산 {args.budget_tokens}. "
            f"양쪽 합계 호출 최대 {plan['overall_calls']}, 토큰 상한 {args.budget_tokens * 2}. "
            "운영 한도 100000은 바꾸지 않는다. 결과 tmp/model_benchmark/pilot. "
            "블라인드 비교표와 열쇠 파일을 분리한다. 임계값 55, 65, 75는 같은 점수로 다시 고른다."
        )
        if not args.confirm_live:
            print("모델 호출은 --live-model --confirm-live 일 때만 합니다.")
            return 2
        output = Path(args.output_dir) if args.output_dir else ROOT / "tmp" / "model_benchmark" / "pilot"
        if not output.is_absolute():
            output = ROOT / output
        return run_model_comparison(
            load_settings(),
            _assert_tmp(output),
            sample_size=args.sample_size,
            budget_tokens=args.budget_tokens,
            max_calls=args.max_calls,
        )
    if args.confirm_live:
        print("confirm-live는 --live-model과 함께 사용합니다.")
        return 2
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    output = Path(args.output_dir) if args.output_dir else ROOT / "tmp" / "replay" / stamp
    if not output.is_absolute():
        output = ROOT / output
    dates = {item.strip() for item in args.dates.split(",") if item.strip()} or None
    return replay(output, dates)


if __name__ == "__main__":
    raise SystemExit(main())
