from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class CollectWindow:
    start_date: date
    end_date: date

    @property
    def run_date_label(self) -> str:
        return self.end_date.isoformat()


def compute_collect_window(today: date | None = None) -> CollectWindow:
    base = today or date.today()
    target_date = base - timedelta(days=1)
    target_weekday = target_date.weekday()

    if target_weekday == 6:
        start_date = target_date - timedelta(days=2)
    elif target_weekday == 5:
        start_date = target_date - timedelta(days=1)
    else:
        start_date = target_date

    return CollectWindow(start_date=start_date, end_date=target_date)
