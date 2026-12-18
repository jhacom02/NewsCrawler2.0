"""06:00 진입점.

2026-12-21부터 2026-12-31까지의 영업일에는 Legacy를 실행한 뒤 Improved를 이어서 실행한다.
그 밖에는 Legacy만 실행한다. Improved는 텔레그램을 보내지 않고 운영 날짜 루트에 쓰지 않는다.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.dates import CollectWindow, compute_collect_window, rest_day_reason
from common.io_json import atomic_write_json
from common.run_context import current_run, finish_run
from main import run_pipeline

VALIDATION_START = date(2026, 12, 21)
VALIDATION_END = date(2026, 12, 31)
_ATTEMPTED = {"started", "complete", "failed"}


def validation_active(today: date) -> bool:
    return VALIDATION_START <= today <= VALIDATION_END


def _approval_path(results_dir: Path) -> Path:
    return results_dir / "_validation" / "live_comparison_approved.json"


def _state_path(results_dir: Path, today: date) -> Path:
    return results_dir / "_validation" / f"{today.isoformat()}.json"


def live_comparison_approved(results_dir: Path) -> bool:
    return _approval_path(results_dir).is_file()


def _load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"profiles": {}}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {"profiles": {}}
    if not isinstance(data, dict):
        return {"profiles": {}}
    data.setdefault("profiles", {})
    return data


def _window_from_state(state: dict[str, Any], today: date, compute_window: Callable[[date], CollectWindow]) -> CollectWindow:
    start = str(state.get("collect_start_date") or "")
    end = str(state.get("collect_end_date") or "")
    if start and end:
        return CollectWindow(date.fromisoformat(start), date.fromisoformat(end))
    return compute_window(today)


def _job_kwargs(name: str, window: CollectWindow, results_dir: Path, logs_dir: Path, output_dir: Path) -> dict[str, Any]:
    common = {
        "collect_start": window.start_date.isoformat(),
        "collect_end": window.end_date.isoformat(),
        "search_date": window.run_date_label,
        "record_search_discovery": True,
        "promote": False,
        "dry_run": False,
    }
    if name == "legacy":
        return {
            **common,
            "profile": "legacy",
            "no_telegram": False,
            "no_excel": False,
        }
    return {
        **common,
        "profile": "improved",
        "no_telegram": True,
        "no_excel": True,
        "results_dir": results_dir / "validation_improved",
        "logs_dir": logs_dir / "improved",
        "output_dir": output_dir / "validation_improved",
    }


def run_daily(
    *,
    today: date | None = None,
    results_dir: Path | None = None,
    logs_dir: Path | None = None,
    output_dir: Path | None = None,
    runner: Callable[..., int] | None = None,
    compute_window: Callable[[date], CollectWindow] = compute_collect_window,
    retry_failed: bool = False,
    approved: bool | None = None,
) -> int:
    today = today or date.today()
    if results_dir is None or logs_dir is None or output_dir is None:
        from common.settings import load_settings

        loaded = load_settings()
        results_dir = results_dir or loaded.results_dir
        logs_dir = logs_dir or loaded.logs_dir
        output_dir = output_dir or loaded.output_dir
    execute = runner or run_pipeline
    is_approved = live_comparison_approved(results_dir) if approved is None else approved
    if rest_day_reason(today) or not validation_active(today) or not is_approved:
        return execute()

    path = _state_path(results_dir, today)
    state = _load_state(path)
    window = _window_from_state(state, today, compute_window)
    state["orchestration_date"] = today.isoformat()
    state["collect_start_date"] = window.start_date.isoformat()
    state["collect_end_date"] = window.end_date.isoformat()
    state["search_date"] = window.run_date_label
    state["experiment"] = "same_collect_window"
    state["separate_from"] = "same_candidate_model_comparison"
    state.setdefault("profiles", {})
    atomic_write_json(path, state)

    legacy_code = 0
    for name in ("legacy", "improved"):
        profile_state = state["profiles"].get(name) or {}
        status = str(profile_state.get("status") or "")
        if status in _ATTEMPTED and not (retry_failed and status == "failed"):
            if name == "legacy" and status == "failed":
                legacy_code = int(profile_state.get("exit_code") or 1)
            continue
        state["profiles"][name] = {"status": "started"}
        atomic_write_json(path, state)
        try:
            code = int(execute(**_job_kwargs(name, window, results_dir, logs_dir, output_dir)))
        except Exception:
            code = 1
            ctx = current_run()
            if (
                ctx is not None
                and ctx.pipeline_status == "running"
                and ctx.settings.pipeline_profile == name
            ):
                finish_run("failed")
        state["profiles"][name] = {"status": "complete" if code == 0 else "failed", "exit_code": code}
        atomic_write_json(path, state)
        if name == "legacy":
            legacy_code = code
    return legacy_code


def approve_live(results_dir: Path | None = None) -> int:
    if results_dir is None:
        from common.settings import load_settings

        results_dir = load_settings().results_dir
    payload = {
        "approved_on": date.today().isoformat(),
        "period_start": VALIDATION_START.isoformat(),
        "period_end": VALIDATION_END.isoformat(),
        "improved_telegram": False,
        "per_profile_token_ceiling": 100000,
        "per_profile_call_ceiling": 40,
    }
    atomic_write_json(_approval_path(results_dir), payload)
    print(_approval_path(results_dir))
    return 0


def print_plan(today: date | None = None, *, results_dir: Path | None = None) -> int:
    today = today or date.today()
    reason = rest_day_reason(today)
    if reason:
        print(f"{today.isoformat()} {reason}: 실행하지 않음")
        return 0
    if results_dir is None:
        from common.settings import load_settings

        results_dir = load_settings().results_dir
    if not validation_active(today):
        print(f"{today.isoformat()} Legacy만 실행")
        return 0
    if not live_comparison_approved(results_dir):
        print(f"{today.isoformat()} 승인 파일이 없어 Legacy만 실행")
        return 0
    window = compute_collect_window(today)
    print(
        f"{today.isoformat()} Legacy 후 Improved. "
        f"수집 {window.start_date.isoformat()} ~ {window.end_date.isoformat()}. "
        "Improved는 텔레그램 없음."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="일일 실행. 검증 기간에만 Improved를 이어서 실행한다.")
    parser.add_argument("--plan", action="store_true", help="실행하지 않고 오늘 계획만 출력")
    parser.add_argument("--approve-live", action="store_true", help="검증 기간의 Improved 실호출을 허용하는 파일을 쓴다")
    parser.add_argument("--retry-failed", action="store_true", help="같은 날 실패한 프로필만 한 번 더 실행")
    args = parser.parse_args(argv)
    if args.approve_live:
        return approve_live()
    if args.plan:
        return print_plan()
    return run_daily(retry_failed=args.retry_failed)


if __name__ == "__main__":
    raise SystemExit(main())
