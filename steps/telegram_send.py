from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import requests

from common.logger import PipelineLogger
from common.settings import Settings


def send_telegram_message(
    text: str,
    settings: Settings,
    logger: PipelineLogger,
) -> bool:
    token = settings.telegram_bot_token
    chat_id = settings.telegram_chat_id

    if not token:
        logger.error("TELEGRAM_BOT_TOKEN이 .env에 없습니다")
        return False
    if not chat_id:
        logger.error("TELEGRAM_CHAT_ID가 .env에 없습니다")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": settings.disable_web_page_preview,
    }

    try:
        response = requests.post(url, json=payload, timeout=30)
    except requests.RequestException as exc:
        logger.error("텔레그램 전송 예외", exc)
        return False

    if response.status_code == 200:
        data = response.json()
        if data.get("ok"):
            return True

    logger.error(f"텔레그램 전송 실패: status={response.status_code}, body={response.text}")
    return False


def _save_failed_messages(messages: list[str], settings: Settings) -> Path:
    logs_dir = settings.logs_dir
    logs_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = logs_dir / f"telegram_failed_{timestamp}.txt"
    with open(path, "w", encoding="utf-8") as f:
        for i, msg in enumerate(messages, 1):
            f.write(f"===== Message {i}/{len(messages)} =====\n")
            f.write(msg)
            f.write("\n\n")
    return path


def send_telegram_messages(
    messages: list[str],
    settings: Settings,
    logger: PipelineLogger,
) -> None:
    if not messages:
        logger.info("전송할 메시지가 없습니다")
        return

    failed_from_index: int | None = None

    for i, message in enumerate(messages):
        logger.info(f"텔레그램 전송 ({i + 1}/{len(messages)}, {len(message)}자)...")
        success = send_telegram_message(message, settings, logger)
        if not success:
            failed_from_index = i
            break
        if i < len(messages) - 1:
            time.sleep(settings.request_delay)

    if failed_from_index is not None:
        failed = messages[failed_from_index:]
        path = _save_failed_messages(failed, settings)
        logger.error(f"텔레그램 전송 실패: {len(failed)}통 미전송, 저장={path}")
        return

    logger.info(
        f"{settings.search_date} {datetime.now().strftime('%H:%M')} "
        "FICC NewsCrawler 자동 전송 완료"
    )
