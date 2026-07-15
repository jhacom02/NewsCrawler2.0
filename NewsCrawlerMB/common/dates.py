from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class CollectWindow:
    """발행일 기준 수집 구간 (PC와 동일: 전일, 주말이면 Fri부터)."""

    start_date: date
    end_date: date

    @property
    def run_date_label(self) -> str:
        return self.end_date.isoformat()


def compute_collect_window(today: date | None = None) -> CollectWindow:
    """어제(end)를 기준으로, 토요일이면 금–토, 일요일이면 금–일."""
    base = today or date.today()
    target_date = base - timedelta(days=1)
    target_weekday = target_date.weekday()

    if target_weekday == 6:  # Sunday → Fri..Sun
        start_date = target_date - timedelta(days=2)
    elif target_weekday == 5:  # Saturday → Fri..Sat
        start_date = target_date - timedelta(days=1)
    else:
        start_date = target_date

    return CollectWindow(start_date=start_date, end_date=target_date)
