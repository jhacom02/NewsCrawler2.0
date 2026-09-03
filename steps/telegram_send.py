from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import requests

from common.logger import PipelineLogger
from common.settings import Settings
from common.telegram_subscribers import enabled_chat_ids, ingest_start_updates


def send_telegram_message(
    text: str,
    settings: Settings,
    logger: PipelineLogger,
    *,
    chat_id: str = "",
) -> bool:
    token = settings.telegram_bot_token
    target = chat_id or settings.telegram_chat_id

    if not token:
        logger.error("TELEGRAM_BOT_TOKEN이 .env에 없습니다")
        return False
    if not target:
        logger.error("전송 대상 chat_id가 없습니다")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": target,
        "text": text,
        "disable_web_page_preview": settings.disable_web_page_preview,
    }

    try:
        response = requests.post(url, json=payload, timeout=30)
    except requests.RequestException as exc:
        logger.error(f"텔레그램 전송 예외 (chat_id={target})", exc)
        return False

    if response.status_code == 200:
        data = response.json()
        if data.get("ok"):
            return True

    logger.error(f"텔레그램 전송 실패 (chat_id={target}): status={response.status_code}, body={response.text}")
    return False


def _save_failed_messages(messages: list[str], settings: Settings, suffix: str = "") -> Path:
    logs_dir = settings.logs_dir
    logs_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"telegram_failed_{timestamp}{suffix}.txt"
    path = logs_dir / name
    with open(path, "w", encoding="utf-8") as f:
        for i, msg in enumerate(messages, 1):
            f.write(f"===== Message {i}/{len(messages)} =====\n")
            f.write(msg)
            f.write("\n\n")
    return path


def _send_to_one(
    messages: list[str],
    settings: Settings,
    logger: PipelineLogger,
    chat_id: str,
) -> bool:
    for i, message in enumerate(messages):
        success = send_telegram_message(message, settings, logger, chat_id=chat_id)
        if not success:
            failed = messages[i:]
            path = _save_failed_messages(failed, settings, suffix=f"_{chat_id}")
            logger.error(f"전송 실패 (chat_id={chat_id}): {len(failed)}통 미전송, 저장={path}")
            return False
        if i < len(messages) - 1:
            time.sleep(settings.request_delay)
    return True


def send_telegram_messages(
    messages: list[str],
    settings: Settings,
    logger: PipelineLogger,
) -> None:
    if not messages:
        logger.info("전송할 메시지가 없습니다")
        return

    ingest_start_updates(settings, logger)
    chat_ids = enabled_chat_ids(settings)
    if not chat_ids and settings.telegram_chat_id:
        chat_ids = [settings.telegram_chat_id]

    if not chat_ids:
        logger.error("전송 대상이 없습니다 (구독자 0명, TELEGRAM_CHAT_ID 미설정)")
        return

    logger.info(f"텔레그램 브로드캐스트: {len(messages)}통 × {len(chat_ids)}명")

    ok_count = 0
    for cid in chat_ids:
        if _send_to_one(messages, settings, logger, cid):
            ok_count += 1
        if cid != chat_ids[-1]:
            time.sleep(settings.request_delay)

    logger.info(
        f"{settings.search_date} {datetime.now().strftime('%H:%M')} "
        f"FICC NewsCrawler 전송 완료 ({ok_count}/{len(chat_ids)}명 성공)"
    )
