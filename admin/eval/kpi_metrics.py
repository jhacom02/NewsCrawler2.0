from __future__ import annotations

from typing import Any


def _na(numerator: int | None, denominator: int | None) -> dict[str, Any]:
    if denominator is None or denominator <= 0 or numerator is None:
        return {"value": None, "numerator": numerator or 0, "denominator": denominator or 0, "status": "NA"}
    return {
        "value": numerator / denominator,
        "numerator": numerator,
        "denominator": denominator,
        "status": "ok",
    }


def selection_kpis(review: dict[str, Any] | None) -> dict[str, Any]:
    """사람 라벨이 있는 행만 분모로 쓴다. 전체 Recall로 확대하지 않는다."""
    if not review:
        return {"precision_at_3": _na(None, 0), "labeled_rows": 0}
    labeled = 0
    important_selected = 0
    selected_labeled = 0
    for category in review.get("categories") or []:
        for row in category.get("selected") or []:
            label = str(row.get("human_label") or "")
            if not label:
                continue
            selected_labeled += 1
            labeled += 1
            if label == "important":
                important_selected += 1
    return {
        "precision_at_3": _na(important_selected, selected_labeled),
        "labeled_rows": labeled,
        "note": "선정 행 중 라벨이 있는 행만 사용. 모집단 Recall 아님.",
    }


def dedupe_kpis(review: dict[str, Any] | None) -> dict[str, Any]:
    if not review:
        return {"pairwise_precision": _na(None, 0), "pairwise_recall": _na(None, None)}
    labeled = 0
    true_positive = 0
    false_positive = 0
    for item in review.get("items") or []:
        label = str(item.get("human_label") or "")
        if label not in {"duplicate", "not_duplicate"}:
            continue
        labeled += 1
        predicted = bool(item.get("live_drop"))
        if label == "duplicate" and predicted:
            true_positive += 1
        elif label == "not_duplicate" and predicted:
            false_positive += 1
    precision = _na(true_positive, true_positive + false_positive)
    return {
        "pairwise_precision": precision,
        "pairwise_recall": _na(None, None),
        "labeled_pairs": labeled,
        "note": "후보로 제시된 쌍만 포함한다. Recall은 후보 밖 표본이 없으면 NA.",
    }
