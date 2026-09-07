from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from common.logger import PipelineLogger
from common.settings import BASE_DIR, Settings

_FILENAME = "telegram_subscribers.json"


def _subscribers_path(settings: Settings) -> Path:
    return BASE_DIR / "admin" / "telegram_admin" / "subscribers" / _FILENAME


def _empty() -> dict[str, Any]:
    return {"last_update_id": 0, "subscribers": {}}


def load_subscribers(settings: Settings) -> dict[str, Any]:
    path = _subscribers_path(settings)
    if not path.exists():
        return _empty()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _empty()
        data.setdefault("last_update_id", 0)
        data.setdefault("subscribers", {})
        return data
    except (OSError, json.JSONDecodeError):
        return _empty()


def save_subscribers(settings: Settings, data: dict[str, Any]) -> None:
    path = _subscribers_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def enabled_chat_ids(settings: Settings) -> list[str]:
    data = load_subscribers(settings)
    return [
        cid
        for cid, info in data.get("subscribers", {}).items()
        if info.get("enabled", False)
    ]


def add_subscriber(
    settings: Settings,
    chat_id: str | int,
    *,
    username: str = "",
) -> None:
    data = load_subscribers(settings)
    cid = str(chat_id)
    now = datetime.now().isoformat(timespec="seconds")
    if cid in data["subscribers"]:
        data["subscribers"][cid]["last_seen"] = now
    else:
        data["subscribers"][cid] = {
            "enabled": True,
            "username": username,
            "first_seen": now,
            "last_seen": now,
        }
    save_subscribers(settings, data)


def set_enabled(settings: Settings, chat_id: str | int, enabled: bool) -> bool:
    data = load_subscribers(settings)
    cid = str(chat_id)
    if cid not in data["subscribers"]:
        return False
    data["subscribers"][cid]["enabled"] = enabled
    save_subscribers(settings, data)
    return True


def remove_subscriber(settings: Settings, chat_id: str | int) -> bool:
    data = load_subscribers(settings)
    cid = str(chat_id)
    if cid not in data["subscribers"]:
        return False
    del data["subscribers"][cid]
    save_subscribers(settings, data)
    return True


def bot_api_url(settings: Settings, method: str) -> str:
    base = settings.telegram_api_base.rstrip("/")
    return f"{base}/bot{settings.telegram_bot_token}/{method}"


def _get_updates(settings: Settings, offset: int) -> list[dict[str, Any]] | None:
    url = bot_api_url(settings, "getUpdates")
    try:
        resp = requests.get(
            url,
            params={"offset": offset, "timeout": 0},
            timeout=15,
        )
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    payload = resp.json()
    if not payload.get("ok"):
        return None
    result = payload.get("result") or []
    return result if isinstance(result, list) else []


def ingest_start_updates(settings: Settings, logger: PipelineLogger) -> int:
    token = settings.telegram_bot_token
    if not token:
        logger.info("TELEGRAM_BOT_TOKEN이 없어 /start ingest를 스킵합니다")
        return 0

    data = load_subscribers(settings)
    offset = int(data.get("last_update_id") or 0)
    if offset:
        offset += 1

    added = 0
    while True:
        updates = _get_updates(settings, offset)
        if updates is None:
            logger.error("getUpdates 실패, 기존 구독자로 전송을 계속합니다")
            return added
        if not updates:
            break

        now = datetime.now().isoformat(timespec="seconds")
        for upd in updates:
            update_id = int(upd.get("update_id") or 0)
            if update_id >= offset:
                offset = update_id + 1

            msg = upd.get("message") or {}
            text = str(msg.get("text") or "").strip()
            chat = msg.get("chat") or {}
            chat_id = chat.get("id")
            if text != "/start" or chat_id is None:
                continue

            cid = str(chat_id)
            username = str(chat.get("username") or chat.get("first_name") or "")
            existing = data["subscribers"].get(cid)
            if existing and not existing.get("enabled", False):
                logger.info(f"/start ignored (disabled): {cid}")
                continue
            if existing:
                existing["last_seen"] = now
                if username:
                    existing["username"] = username
            else:
                data["subscribers"][cid] = {
                    "enabled": True,
                    "username": username,
                    "first_seen": now,
                    "last_seen": now,
                }
                added += 1

        data["last_update_id"] = offset - 1
        save_subscribers(settings, data)

    if added:
        logger.info(f"/start ingest: 신규 {added}명")
    return added
