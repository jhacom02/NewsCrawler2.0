from __future__ import annotations

import hashlib
import json
import subprocess
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from common.settings import Settings, results_day_dir


@dataclass
class RunContext:
    settings: Settings
    run_id: str
    run_dir: Path
    kind: str
    promote: bool
    force_promote: bool
    search_status: str = ""
    pipeline_status: str = "running"
    telegram_sent: bool = False
    started_at: str = ""
    finished_at: str = ""
    notes: list[str] = field(default_factory=list)

    def manifest(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "collect_start_date": self.settings.collect_start_date,
            "collect_end_date": self.settings.collect_end_date,
            "search_date": self.settings.search_date,
            "kind": self.kind,
            "pipeline_profile": self.settings.pipeline_profile,
            "search_status": self.search_status,
            "pipeline_status": self.pipeline_status,
            "telegram_sent": self.telegram_sent,
            "promoted": self.promote,
            "notes": list(self.notes),
            "fingerprint": _fingerprint(self.settings),
        }


_CURRENT: ContextVar[RunContext | None] = ContextVar("newscrawler_run", default=None)


def _fingerprint(settings: Settings) -> dict[str, Any]:
    prompts = {}
    try:
        from steps.ai_prompts import AI_SORT_SYSTEM_PROMPT, AI_SUMMARY_SYSTEM_PROMPT
        from steps.ai_prompts_improved import (
            AI_SORT_SYSTEM_PROMPT_IMPROVED,
            AI_SUMMARY_SYSTEM_PROMPT_IMPROVED,
        )

        named = {
            "sort_legacy": AI_SORT_SYSTEM_PROMPT,
            "summary_legacy": AI_SUMMARY_SYSTEM_PROMPT,
            "sort_improved": AI_SORT_SYSTEM_PROMPT_IMPROVED,
            "summary_improved": AI_SUMMARY_SYSTEM_PROMPT_IMPROVED,
        }
        prompts = {
            name: hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
            for name, text in named.items()
        }
    except Exception:
        prompts = {}
    revision = ""
    dirty = None
    try:
        root = Path(__file__).resolve().parent.parent
        revision = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=root,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        porcelain = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=root,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        dirty = bool(porcelain.strip())
    except Exception:
        revision = ""
        dirty = None
    return {
        "code_revision": revision,
        "code_dirty": dirty,
        "model": settings.openai_model,
        "title_sequence_threshold": settings.title_sequence_threshold,
        "title_jaccard_threshold": settings.title_jaccard_threshold,
        "body_cosine_threshold": settings.body_tfidf_cosine_threshold,
        "body_shadow_threshold": settings.body_dedupe_shadow_threshold,
        "importance_min_score": settings.importance_min_score,
        "max_daily_ai_calls": settings.max_daily_ai_calls,
        "max_daily_ai_total_tokens": settings.max_daily_ai_total_tokens,
        "prompts": prompts,
    }


def current_run() -> RunContext | None:
    return _CURRENT.get()


def begin_run(settings: Settings, *, kind: str, force_promote: bool = False) -> RunContext:
    started = datetime.now().astimezone()
    run_id = started.strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    day_dir = results_day_dir(settings)
    run_dir = day_dir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    protected = day_root_protected(day_dir)
    if force_promote:
        promote = True
    elif kind == "experiment":
        promote = False
    else:
        promote = not protected
    ctx = RunContext(
        settings=settings,
        run_id=run_id,
        run_dir=run_dir,
        kind=kind,
        promote=promote,
        force_promote=force_promote,
        started_at=started.isoformat(timespec="seconds"),
    )
    if kind == "experiment" and not force_promote:
        ctx.notes.append("실험 실행은 날짜 루트로 승격하지 않음")
    elif protected and not force_promote:
        ctx.notes.append("기존 날짜 결과는 유지하고 이 실행은 runs 아래에만 저장")
    _CURRENT.set(ctx)
    return ctx


def day_root_protected(day_dir: Path) -> bool:
    manifest_path = day_dir / "run_manifest.json"
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict) and data.get("promoted") and data.get("search_status") in {
            "complete",
            "empty",
        }:
            return True
        if isinstance(data, dict) and data.get("telegram_sent"):
            return True
    return (day_dir / "01_search_raw.json").exists() or (day_dir / "09_top3_selected.json").exists()


def set_promote_for_search(status: str) -> None:
    ctx = current_run()
    if ctx is None:
        return
    ctx.search_status = status
    if status not in {"complete", "empty"}:
        ctx.promote = False
        ctx.notes.append(f"검색 상태 {status}: 날짜 루트 파일을 갱신하지 않음")
        return
    if ctx.force_promote:
        ctx.promote = True
        return
    if day_root_protected(results_day_dir(ctx.settings)):
        ctx.promote = False


def finish_run(pipeline_status: str) -> None:
    from common.io_json import atomic_write_json

    ctx = current_run()
    if ctx is None:
        return
    ctx.pipeline_status = pipeline_status
    ctx.finished_at = datetime.now().astimezone().isoformat(timespec="seconds")
    payload = ctx.manifest()
    atomic_write_json(ctx.run_dir / "run_manifest.json", payload)
    if ctx.promote:
        atomic_write_json(results_day_dir(ctx.settings) / "run_manifest.json", payload)
