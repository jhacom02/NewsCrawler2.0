from __future__ import annotations

import re

_JO_EOK = re.compile(
    r"(\d+(?:\.\d+)?)\s*조(?:\s*(\d{1,3}(?:,\d{3})*|\d+)\s*억)?"
)
_EOK = re.compile(r"(\d{1,3}(?:,\d{3})*|\d+(?:\.\d+)?)\s*억")
_PCT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_BP = re.compile(r"(\d+(?:\.\d+)?)\s*bp", re.IGNORECASE)


def _eok_amount(raw: str) -> int:
    return int(round(float(raw.replace(",", "")) * 1))


def material_numbers(text: str) -> set[str]:
    found: set[str] = set()
    consumed: list[tuple[int, int]] = []
    for match in _JO_EOK.finditer(text or ""):
        jo = float(match.group(1))
        extra = match.group(2)
        eok = int(round(jo * 10000))
        if extra:
            eok += int(extra.replace(",", ""))
        found.add(f"eok:{eok}")
        consumed.append(match.span())
    for match in _EOK.finditer(text or ""):
        if any(start <= match.start() < end for start, end in consumed):
            continue
        found.add(f"eok:{_eok_amount(match.group(1))}")
    for match in _PCT.finditer(text or ""):
        found.add(f"pct:{match.group(1)}")
    for match in _BP.finditer(text or ""):
        found.add(f"bp:{match.group(1)}")
    return found


def numbers_grounded(summary: str, source: str) -> list[str]:
    source_nums = material_numbers(source)
    return sorted(num for num in material_numbers(summary) if num not in source_nums)
