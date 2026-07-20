from __future__ import annotations

import argparse
import json
import mimetypes
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from admin.eval.selection_review import normalize_selection_label
from common.models import Article
from common.settings import load_settings

ADMIN_DIR = Path(__file__).resolve().parent
HOST = "127.0.0.1"
DEFAULT_PORT = 8787

_MIN_RATE_N = 5
_TOP_N = 3
_VALID_SUIT = frozenset({"high", "medium", "low"})


def _results_root() -> Path:
    settings = load_settings()
    return Path(settings.results_dir)


def _day_dir(date: str) -> Path:
    return _results_root() / date


def _list_dates() -> list[str]:
    root = _results_root()
    if not root.exists():
        return []
    dates = [
        p.name
        for p in root.iterdir()
        if p.is_dir() and len(p.name) == 10 and p.name[4] == "-" and p.name[7] == "-"
    ]
    return sorted(dates, reverse=True)


def _read_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _patch_dedupe(existing: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    labels = {
        (
            str(item.get("source") or ""),
            str((item.get("candidate") or {}).get("article_id") or ""),
            str((item.get("representative") or {}).get("article_id") or ""),
        ): item
        for item in (patch.get("items") or [])
    }
    for item in existing.get("items") or []:
        key = (
            str(item.get("source") or ""),
            str((item.get("candidate") or {}).get("article_id") or ""),
            str((item.get("representative") or {}).get("article_id") or ""),
        )
        if key in labels:
            upd = labels[key]
            if "human_label" in upd:
                item["human_label"] = upd["human_label"]
            if "memo" in upd:
                item["memo"] = upd["memo"]
    return existing


def _patch_selection(existing: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    by_cat = {
        str(c.get("category") or ""): c for c in (patch.get("categories") or [])
    }
    for cat in existing.get("categories") or []:
        name = str(cat.get("category") or "")
        src = by_cat.get(name)
        if not src:
            continue
        for kind in ("selected", "near_miss"):
            upd_map = {
                str(r.get("article_id") or ""): r for r in (src.get(kind) or [])
            }
            for row in cat.get(kind) or []:
                aid = str(row.get("article_id") or "")
                if aid in upd_map:
                    upd = upd_map[aid]
                    if "human_label" in upd:
                        row["human_label"] = upd["human_label"]
                    if "human_suitability" in upd:
                        row["human_suitability"] = upd["human_suitability"]
                    if "memo" in upd:
                        row["memo"] = upd["memo"]
    return existing


def _rate(num: int, den: int) -> float | None:
    if den < _MIN_RATE_N:
        return None
    return round(num / den, 4)


def _suit_of(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in _VALID_SUIT:
        return text
    return "not_evaluated"


def _meets_threshold(suit: str, tau: str) -> bool:
    if suit not in _VALID_SUIT:
        return False
    if tau == "high_only":
        return suit == "high"
    if tau == "high_or_medium":
        return suit in {"high", "medium"}
    return False


def _sort_key_article(a: Article) -> tuple:
    return (
        -(a.final_score or 0),
        -(a.bonus_score or 0),
        a.ai_rank if a.ai_rank is not None else 10**9,
        a.search_order,
    )


def _iter_review_rows(selection: dict[str, Any] | None):
    if not selection:
        return
    for cat in selection.get("categories") or []:
        name = str(cat.get("category") or "")
        for kind in ("selected", "near_miss"):
            for row in cat.get(kind) or []:
                yield name, kind, row


def _label_kpi_from_selection(selection: dict[str, Any] | None) -> dict[str, Any]:
    """A. Label-based metrics from selection_review only."""
    band_stats: dict[str, dict[str, int]] = {
        k: {"n_band": 0, "important": 0, "not_important": 0, "unsure": 0, "n_decided": 0}
        for k in ("high", "medium", "low", "not_evaluated")
    }
    agree_n = 0
    agree_match = 0
    human_labeled = 0
    review_total = 0
    matrix: dict[str, dict[str, int]] = {
        ai: {h: 0 for h in ("high", "medium", "low")} for ai in ("high", "medium", "low")
    }

    if selection:
        for _cat, kind, row in _iter_review_rows(selection):
            review_total += 1
            ai_suit = _suit_of(row.get("suitability"))
            if kind == "selected":
                band_stats[ai_suit]["n_band"] += 1
                label = normalize_selection_label(str(row.get("human_label") or ""))
                if label == "important":
                    band_stats[ai_suit]["important"] += 1
                    band_stats[ai_suit]["n_decided"] += 1
                elif label == "not_important":
                    band_stats[ai_suit]["not_important"] += 1
                    band_stats[ai_suit]["n_decided"] += 1
                elif label == "unsure":
                    band_stats[ai_suit]["unsure"] += 1

            human_suit = str(row.get("human_suitability") or "").strip().lower()
            if human_suit in _VALID_SUIT:
                human_labeled += 1
            if ai_suit in _VALID_SUIT and human_suit in _VALID_SUIT:
                agree_n += 1
                matrix[ai_suit][human_suit] += 1
                if ai_suit == human_suit:
                    agree_match += 1

    by_band: dict[str, Any] = {}
    for band, st in band_stats.items():
        by_band[band] = {
            **st,
            "important_rate": _rate(st["important"], st["n_decided"]),
        }

    return {
        "top3_important_by_ai_suitability": by_band,
        "ai_human_suitability_agreement": {
            "n": agree_n,
            "matches": agree_match,
            "rate": _rate(agree_match, agree_n),
        },
        "human_suitability_coverage": {
            "labeled": human_labeled,
            "total": review_total,
        },
        "ai_human_suitability_matrix": matrix,
    }


def _threshold_kpi_from_scored(
    scored: list[Article] | None,
    selection: dict[str, Any] | None,
    live_top_ids: set[str] | None,
) -> dict[str, Any]:
    """B. Full-candidate metrics from 08_bonus_scored.json."""
    empty: dict[str, Any] = {
        "available": False,
        "suitability_distribution": {},
        "by_category_distribution": {},
        "thresholds": {},
        "note": "08_bonus_scored.json not found",
    }
    if scored is None:
        return empty

    active = [a for a in scored if not a.drop]
    dist = {"high": 0, "medium": 0, "low": 0, "not_evaluated": 0}
    by_cat: dict[str, dict[str, int]] = {}
    for a in active:
        suit = _suit_of(a.suitability)
        dist[suit] = dist.get(suit, 0) + 1
        bucket = by_cat.setdefault(
            a.category, {"high": 0, "medium": 0, "low": 0, "not_evaluated": 0}
        )
        bucket[suit] = bucket.get(suit, 0) + 1

    # importance labels keyed by article_id (review)
    importance: dict[str, str] = {}
    if selection:
        for _cat, _kind, row in _iter_review_rows(selection):
            aid = str(row.get("article_id") or "")
            label = normalize_selection_label(str(row.get("human_label") or ""))
            if aid and label in {"important", "not_important", "unsure"}:
                importance[aid] = label

    live_ids = live_top_ids or set()
    if selection and not live_ids:
        for _cat, kind, row in _iter_review_rows(selection):
            if kind == "selected":
                aid = str(row.get("article_id") or "")
                if aid:
                    live_ids.add(aid)

    by_category: dict[str, list[Article]] = defaultdict(list)
    for a in active:
        by_category[a.category].append(a)

    categories = sorted(by_category.keys())
    n_cats = len(categories) or 1

    thresholds_out: dict[str, Any] = {}
    for tau in ("high_only", "high_or_medium"):
        strict_counts: list[int] = []
        soft_counts: list[int] = []
        empty_cats = 0
        below_three = 0
        new_pick_total = 0
        labeled_important = 0
        labeled_decided = 0

        for category in categories:
            items = sorted(by_category[category], key=_sort_key_article)
            eligible = [a for a in items if _meets_threshold(_suit_of(a.suitability), tau)]
            non_eligible = [a for a in items if a not in eligible]

            strict_ids = [a.article_id for a in eligible[:_TOP_N]]
            soft_pick = list(eligible[:_TOP_N])
            if len(soft_pick) < _TOP_N:
                soft_pick.extend(non_eligible[: _TOP_N - len(soft_pick)])
            soft_ids = [a.article_id for a in soft_pick]

            strict_n = len(strict_ids)
            soft_n = len(soft_ids)
            strict_counts.append(strict_n)
            soft_counts.append(soft_n)
            if strict_n == 0:
                empty_cats += 1
            if strict_n < _TOP_N:
                below_three += 1

            new_pick_total += sum(1 for aid in soft_ids if aid not in live_ids)

            for aid in strict_ids:
                label = importance.get(aid)
                if label == "important":
                    labeled_important += 1
                    labeled_decided += 1
                elif label == "not_important":
                    labeled_decided += 1

        thresholds_out[tau] = {
            "strict_avg_return": round(sum(strict_counts) / n_cats, 4),
            "strict_empty_category_rate": round(empty_cats / n_cats, 4),
            "strict_below_topn_rate": round(below_three / n_cats, 4),
            "soft_avg_return": round(sum(soft_counts) / n_cats, 4),
            "new_picks_vs_live_top3": new_pick_total,
            "strict_precision": _rate(labeled_important, labeled_decided),
            "strict_precision_n": labeled_decided,
            "categories": n_cats,
        }

    return {
        "available": True,
        "active_articles": len(active),
        "suitability_distribution": dist,
        "by_category_distribution": by_cat,
        "thresholds": thresholds_out,
        "note": None,
    }


def _kpi_from_reviews(
    dedupe: dict[str, Any] | None,
    selection: dict[str, Any] | None,
    *,
    scored: list[Article] | None = None,
    live_top: list[Article] | None = None,
) -> dict[str, Any]:
    dedupe_kpi: dict[str, Any] = {
        "labeled": 0,
        "duplicate": 0,
        "not_duplicate": 0,
        "unsure": 0,
        "precision": None,
        "false_positives": 0,
    }
    if dedupe:
        for item in dedupe.get("items") or []:
            label = str(item.get("human_label") or "").strip()
            if not label:
                continue
            dedupe_kpi["labeled"] += 1
            if label == "duplicate":
                dedupe_kpi["duplicate"] += 1
            elif label == "not_duplicate":
                dedupe_kpi["not_duplicate"] += 1
                dedupe_kpi["false_positives"] += 1
            elif label == "unsure":
                dedupe_kpi["unsure"] += 1
        decided = dedupe_kpi["duplicate"] + dedupe_kpi["not_duplicate"]
        if decided:
            dedupe_kpi["precision"] = round(dedupe_kpi["duplicate"] / decided, 4)

    sel_kpi: dict[str, Any] = {
        "selected_labeled": 0,
        "top3_important": 0,
        "top3_not_important": 0,
        "top3_unsure": 0,
        "top3_important_rate": None,
        "near_miss_labeled": 0,
        "near_miss_important": 0,
        "near_miss_not_important": 0,
        "near_miss_unsure": 0,
        "miss_rate": None,
    }
    if selection:
        decided_selected = 0
        important_selected = 0
        decided_near = 0
        important_near = 0
        for cat in selection.get("categories") or []:
            for row in cat.get("selected") or []:
                label = normalize_selection_label(str(row.get("human_label") or ""))
                if not label:
                    continue
                sel_kpi["selected_labeled"] += 1
                if label == "important":
                    sel_kpi["top3_important"] += 1
                    important_selected += 1
                    decided_selected += 1
                elif label == "not_important":
                    sel_kpi["top3_not_important"] += 1
                    decided_selected += 1
                elif label == "unsure":
                    sel_kpi["top3_unsure"] += 1
            for row in cat.get("near_miss") or []:
                label = normalize_selection_label(str(row.get("human_label") or ""))
                if not label:
                    continue
                sel_kpi["near_miss_labeled"] += 1
                if label == "important":
                    sel_kpi["near_miss_important"] += 1
                    important_near += 1
                    decided_near += 1
                elif label == "not_important":
                    sel_kpi["near_miss_not_important"] += 1
                    decided_near += 1
                elif label == "unsure":
                    sel_kpi["near_miss_unsure"] += 1
        if decided_selected:
            sel_kpi["top3_important_rate"] = round(
                important_selected / decided_selected, 4
            )
        if decided_near:
            sel_kpi["miss_rate"] = round(important_near / decided_near, 4)

    live_ids = {a.article_id for a in (live_top or []) if not a.drop}
    label_part = _label_kpi_from_selection(selection)
    candidate_part = _threshold_kpi_from_scored(scored, selection, live_ids)
    selection_threshold = {**label_part, **candidate_part}

    return {
        "dedupe": dedupe_kpi,
        "selection": sel_kpi,
        "selection_threshold": selection_threshold,
    }


def _load_articles_file(path: Path) -> list[Article] | None:
    if not path.exists():
        return None
    data = _read_json(path)
    if not isinstance(data, list):
        return None
    return [Article.from_dict(item) for item in data]


class AdminHandler(BaseHTTPRequestHandler):
    server_version = "NewsCrawlerAdmin/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[admin] {self.address_string()} {format % args}")

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(code, raw, "application/json; charset=utf-8")

    def _read_json_body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path in {"/", "/index.html"}:
            self._serve_static("index.html")
            return
        if path.startswith("/static/"):
            rel = path[len("/static/") :]
            self._serve_static(rel)
            return

        if path == "/api/dates":
            self._send_json(200, {"dates": _list_dates()})
            return

        date = (qs.get("date") or [""])[0]
        if path == "/api/review/dedupe":
            if not date:
                self._send_json(400, {"error": "date required"})
                return
            file_path = _day_dir(date) / "dedupe_review.json"
            if not file_path.exists():
                self._send_json(404, {"error": "dedupe_review.json not found", "date": date})
                return
            self._send_json(200, _read_json(file_path))
            return

        if path == "/api/review/selection":
            if not date:
                self._send_json(400, {"error": "date required"})
                return
            file_path = _day_dir(date) / "selection_review.json"
            if not file_path.exists():
                self._send_json(
                    404, {"error": "selection_review.json not found", "date": date}
                )
                return
            self._send_json(200, _read_json(file_path))
            return

        if path == "/api/kpi":
            if not date:
                self._send_json(400, {"error": "date required"})
                return
            day = _day_dir(date)
            dedupe = None
            selection = None
            dedupe_path = day / "dedupe_review.json"
            sel_path = day / "selection_review.json"
            if dedupe_path.exists():
                dedupe = _read_json(dedupe_path)
            if sel_path.exists():
                selection = _read_json(sel_path)
            scored = _load_articles_file(day / "08_bonus_scored.json")
            live_top = _load_articles_file(day / "09_top3_selected.json")
            self._send_json(
                200,
                {
                    "date": date,
                    "kpi": _kpi_from_reviews(
                        dedupe, selection, scored=scored, live_top=live_top
                    ),
                },
            )
            return

        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        date = (qs.get("date") or [""])[0]
        if not date:
            self._send_json(400, {"error": "date required"})
            return

        try:
            payload = self._read_json_body()
        except json.JSONDecodeError:
            self._send_json(400, {"error": "invalid json"})
            return

        day = _day_dir(date)
        if path == "/api/review/dedupe":
            file_path = day / "dedupe_review.json"
            if not file_path.exists():
                self._send_json(404, {"error": "dedupe_review.json not found"})
                return
            existing = _read_json(file_path)
            updated = _patch_dedupe(existing, payload)
            _write_json(file_path, updated)
            self._send_json(200, {"ok": True, "path": str(file_path)})
            return

        if path == "/api/review/selection":
            file_path = day / "selection_review.json"
            if not file_path.exists():
                self._send_json(404, {"error": "selection_review.json not found"})
                return
            existing = _read_json(file_path)
            updated = _patch_selection(existing, payload)
            _write_json(file_path, updated)
            self._send_json(200, {"ok": True, "path": str(file_path)})
            return

        self._send_json(404, {"error": "not found"})

    def _serve_static(self, rel: str) -> None:
        safe = Path(rel)
        if ".." in safe.parts:
            self._send_json(403, {"error": "forbidden"})
            return
        target = (ADMIN_DIR / safe).resolve()
        if not str(target).startswith(str(ADMIN_DIR.resolve())):
            self._send_json(403, {"error": "forbidden"})
            return
        if not target.exists() or not target.is_file():
            self._send_json(404, {"error": "static not found"})
            return
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type.endswith("javascript"):
            content_type = f"{content_type}; charset=utf-8"
        self._send(200, target.read_bytes(), content_type)


def run_server(host: str = HOST, port: int = DEFAULT_PORT) -> None:
    load_settings()
    results = _results_root()
    print(f"NewsCrawler admin UI")
    print(f"  results root: {results}")
    print(f"  open: http://{host}:{port}/")
    httpd = ThreadingHTTPServer((host, port), AdminHandler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
    finally:
        httpd.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Local HTML admin for review JSON")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
