from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache


@dataclass(frozen=True)
class CollectWindow:
    start_date: date
    end_date: date

    @property
    def run_date_label(self) -> str:
        return self.end_date.isoformat()


@cache
def _kr_holidays():
    import holidays
    return holidays.country_holidays("KR")


def rest_day_reason(day: date) -> str | None:
    name = _kr_holidays().get(day)
    if day.weekday() >= 5:
        weekend = "토요일" if day.weekday() == 5 else "일요일"
        return f"{weekend}({name})" if name else weekend
    return str(name) if name else None


def compute_collect_window(today: date | None = None) -> CollectWindow:
    base = today or date.today()
    end_date = base - timedelta(days=1)
    start_date = end_date
    while rest_day_reason(start_date):
        start_date -= timedelta(days=1)
    return CollectWindow(start_date=start_date, end_date=end_date)
