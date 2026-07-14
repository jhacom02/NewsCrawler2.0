from __future__ import annotations

import argparse
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from news_crawler.eval.selection_review import normalize_selection_label
from news_crawler.settings import BASE_DIR, load_settings

STATIC_DIR = Path(__file__).resolve().parent / "static"
HOST = "127.0.0.1"
DEFAULT_PORT = 8787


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
                    if "memo" in upd:
                        row["memo"] = upd["memo"]
    return existing


def _kpi_from_reviews(dedupe: dict[str, Any] | None, selection: dict[str, Any] | None) -> dict[str, Any]:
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
            # near-miss important = Top3 누락
            sel_kpi["miss_rate"] = round(important_near / decided_near, 4)

    return {"dedupe": dedupe_kpi, "selection": sel_kpi}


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
            self._send_json(
                200,
                {
                    "date": date,
                    "kpi": _kpi_from_reviews(dedupe, selection),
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
        target = (STATIC_DIR / safe).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())):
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
    # touch BASE_DIR so package root is clear for operators
    _ = BASE_DIR
    run_server(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
