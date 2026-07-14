from __future__ import annotations

import sys
import traceback
from datetime import datetime
from pathlib import Path

from news_crawler.settings import Settings


class PipelineLogger:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.logs_dir = settings.logs_dir
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.logs_dir / f"log_{settings.search_date}.txt"
        self._error_count = 0

    def _write(self, message: str) -> None:
        line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {message}"
        print(line, flush=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def info(self, message: str) -> None:
        self._write(f"[INFO] {message}")

    def step(self, step: str, message: str) -> None:
        self._write(f"[{step}] {message}")

    def error(self, message: str, exc: BaseException | None = None) -> None:
        self._error_count += 1
        if exc:
            tb = traceback.format_exc()
            self._write(f"[ERROR] {message} | {exc}\n{tb}")
        else:
            self._write(f"[ERROR] {message}")

    def exception(self, step: str, message: str, exc: BaseException) -> None:
        self._error_count += 1
        self._write(f"[{step}] {message} | {type(exc).__name__}: {exc}")

    def step_counts(
        self,
        step: str,
        input_count: int,
        output_count: int,
        *,
        removed_count: int = 0,
        error_count: int = 0,
        extra: str = "",
    ) -> None:
        suffix = f" | {extra}" if extra else ""
        self._write(
            f"[{step}] 입력 {input_count}건 → 출력 {output_count}건, "
            f"제거 {removed_count}건, 오류 {error_count}건{suffix}"
        )

    @property
    def total_errors(self) -> int:
        return self._error_count
