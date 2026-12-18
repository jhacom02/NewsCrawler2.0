from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

from common.dates import CollectWindow
from common.settings import load_settings
from main import apply_run_overrides
from tools.validation_daily import run_daily


def _dirs(tmp_path: Path) -> dict:
    return {
        "results_dir": tmp_path / "results",
        "logs_dir": tmp_path / "logs",
        "output_dir": tmp_path / "excel",
    }


def test_overrides_keep_profile_window_and_budget(tmp_path: Path) -> None:
    base = replace(load_settings(), pipeline_profile="legacy", max_daily_ai_calls=40, max_daily_ai_total_tokens=100000)
    adjusted = apply_run_overrides(
        base,
        profile="improved",
        collect_start="2026-12-18",
        collect_end="2026-12-20",
        search_date="2026-12-20",
        results_dir=tmp_path / "validation_improved",
        logs_dir=tmp_path / "logs",
        record_search_discovery=True,
    )
    assert adjusted.pipeline_profile == "improved"
    assert adjusted.collect_start_date == "2026-12-18"
    assert adjusted.collect_end_date == "2026-12-20"
    assert adjusted.search_date == "2026-12-20"
    assert adjusted.results_dir == tmp_path / "validation_improved"
    assert adjusted.logs_dir == tmp_path / "logs"
    assert adjusted.record_search_discovery is True
    assert adjusted.max_daily_ai_calls == 40
    assert adjusted.max_daily_ai_total_tokens == 100000


def test_outside_validation_runs_legacy_only(tmp_path: Path) -> None:
    calls: list[dict] = []

    def runner(**kwargs):
        calls.append(kwargs)
        return 0

    assert run_daily(today=date(2026, 12, 18), runner=runner, **_dirs(tmp_path)) == 0
    assert run_daily(today=date(2027, 1, 1), runner=runner, **_dirs(tmp_path / "next")) == 0
    assert calls == [{}, {}]


def test_validation_day_runs_legacy_then_improved_once(tmp_path: Path) -> None:
    calls: list[dict] = []
    seen: list[date] = []

    def compute(day: date) -> CollectWindow:
        seen.append(day)
        return CollectWindow(date(2026, 12, 18), date(2026, 12, 20))

    def runner(**kwargs):
        calls.append(kwargs)
        return 0

    dirs = _dirs(tmp_path)
    assert run_daily(today=date(2026, 12, 21), runner=runner, compute_window=compute, approved=True, **dirs) == 0
    assert [item.get("profile") for item in calls] == ["legacy", "improved"]
    assert calls[0]["collect_start"] == calls[1]["collect_start"] == "2026-12-18"
    assert calls[0]["collect_end"] == calls[1]["collect_end"] == "2026-12-20"
    assert calls[0]["search_date"] == calls[1]["search_date"] == "2026-12-20"
    assert calls[0]["no_telegram"] is False and calls[0]["promote"] is False
    assert calls[1]["no_telegram"] is True
    assert calls[1]["no_excel"] is True
    assert calls[1]["dry_run"] is False
    assert calls[1]["promote"] is False
    assert calls[1]["results_dir"] == tmp_path / "results" / "validation_improved"
    assert calls[1]["logs_dir"] == tmp_path / "logs" / "improved"
    assert calls[1]["output_dir"] == tmp_path / "excel" / "validation_improved"
    assert "results_dir" not in calls[0]
    assert calls[0]["record_search_discovery"] is True and calls[1]["record_search_discovery"] is True
    assert "max_daily_ai_total_tokens" not in calls[0] and "max_daily_ai_total_tokens" not in calls[1]
    run_daily(today=date(2026, 12, 21), runner=runner, compute_window=compute, approved=True, **dirs)
    assert len(calls) == 2
    assert seen == [date(2026, 12, 21)]
    state = json.loads((tmp_path / "results" / "_validation" / "2026-12-21.json").read_text(encoding="utf-8"))
    assert state["experiment"] == "same_collect_window"
    assert state["separate_from"] == "same_candidate_model_comparison"
    assert state["profiles"]["legacy"]["status"] == "complete"
    assert state["profiles"]["improved"]["status"] == "complete"


def test_validation_without_approval_runs_legacy_only(tmp_path: Path) -> None:
    calls: list[dict] = []

    def runner(**kwargs):
        calls.append(kwargs)
        return 0

    assert run_daily(today=date(2026, 12, 21), runner=runner, approved=False, **_dirs(tmp_path)) == 0
    assert calls == [{}]


def test_rest_day_inside_validation_does_not_start_improved(tmp_path: Path) -> None:
    calls: list[dict] = []

    def runner(**kwargs):
        calls.append(kwargs)
        return 0

    assert run_daily(today=date(2026, 12, 25), runner=runner, **_dirs(tmp_path)) == 0
    assert calls == [{}]


def test_legacy_failure_still_runs_improved_and_keeps_files(tmp_path: Path) -> None:
    calls: list[str] = []
    kept = tmp_path / "results" / "2026-12-20"
    kept.mkdir(parents=True)
    raw = kept / "01_search_raw.json"
    label = kept / "selection_review.json"
    raw.write_text("[]", encoding="utf-8")
    label.write_text('{"human_label":"important"}', encoding="utf-8")
    before_raw = raw.read_bytes()
    before_label = label.read_bytes()

    def runner(**kwargs):
        calls.append(kwargs["profile"])
        if kwargs["profile"] == "legacy":
            return 1
        raise RuntimeError("improved failed")

    code = run_daily(today=date(2026, 12, 21), runner=runner, approved=True, **_dirs(tmp_path))
    assert code == 1
    assert calls == ["legacy", "improved"]
    assert raw.read_bytes() == before_raw
    assert label.read_bytes() == before_label
    state = json.loads((tmp_path / "results" / "_validation" / "2026-12-21.json").read_text(encoding="utf-8"))
    assert state["profiles"]["legacy"]["status"] == "failed"
    assert state["profiles"]["improved"]["status"] == "failed"


def test_improved_failure_does_not_change_legacy_exit(tmp_path: Path) -> None:
    def runner(**kwargs):
        if kwargs["profile"] == "improved":
            return 1
        return 0

    assert run_daily(today=date(2026, 12, 22), runner=runner, approved=True, **_dirs(tmp_path)) == 0


def test_retry_failed_runs_only_failed_profile(tmp_path: Path) -> None:
    calls: list[str] = []

    def runner(**kwargs):
        calls.append(kwargs["profile"])
        return 0 if kwargs["profile"] == "legacy" else 1

    dirs = _dirs(tmp_path)
    run_daily(today=date(2026, 12, 23), runner=runner, approved=True, **dirs)
    run_daily(today=date(2026, 12, 23), runner=runner, approved=True, **dirs)
    run_daily(today=date(2026, 12, 23), runner=runner, retry_failed=True, approved=True, **dirs)
    assert calls == ["legacy", "improved", "improved"]


def test_started_profile_is_not_run_again(tmp_path: Path) -> None:
    results = tmp_path / "results"
    path = results / "_validation" / "2026-12-24.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "collect_start_date": "2026-12-23",
                "collect_end_date": "2026-12-23",
                "search_date": "2026-12-23",
                "profiles": {"legacy": {"status": "started"}, "improved": {"status": "started"}},
            }
        ),
        encoding="utf-8",
    )
    calls: list[dict] = []

    def runner(**kwargs):
        calls.append(kwargs)
        return 0

    assert run_daily(today=date(2026, 12, 24), runner=runner, approved=True, results_dir=results, logs_dir=tmp_path / "logs", output_dir=tmp_path / "excel") == 0
    assert calls == []
