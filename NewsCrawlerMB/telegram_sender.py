import time
from datetime import datetime

import requests

from config import CONFIG, ensure_logs_dir, get_env


def send_telegram_message(text: str) -> bool:
    token = get_env("TELEGRAM_BOT_TOKEN")
    chat_id = get_env("TELEGRAM_CHAT_ID")

    if not token:
        print("오류: TELEGRAM_BOT_TOKEN이 .env에 없습니다")
        return False
    if not chat_id:
        print("오류: TELEGRAM_CHAT_ID가 .env에 없습니다")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": CONFIG["disable_web_page_preview"],
    }

    try:
        response = requests.post(url, json=payload, timeout=30)
    except requests.RequestException as e:
        print(f"텔레그램 전송 예외: {e}")
        return False

    if response.status_code == 200:
        data = response.json()
        if data.get("ok"):
            return True

    print(f"텔레그램 전송 실패: status={response.status_code}")
    print(f"response: {response.text}")
    return False


def split_message_by_blocks(
    header: str,
    blocks: list[str],
    max_chars: int = 3500,
) -> list[str]:
    if not blocks:
        return [header]

    messages: list[str] = []
    current = header

    for block in blocks:
        separator = "\n\n" if current != header else "\n\n"
        candidate = current + separator + block if current != header else current + "\n\n" + block

        if len(candidate) <= max_chars:
            current = candidate
            continue

        if current != header:
            messages.append(current)
            current = block
        else:
            current = header + "\n\n" + block

        if len(current) > max_chars:
            if current.startswith(header):
                body = current[len(header):].lstrip("\n")
                chunks = _force_split_text(body, max_chars - len(header) - 2)
                for i, chunk in enumerate(chunks):
                    prefix = header if i == 0 and not messages else (header + " (계속)" if i > 0 else header)
                    if i == 0 and not messages:
                        messages.append(f"{prefix}\n\n{chunk}")
                    else:
                        messages.append(f"{header} (계속)\n\n{chunk}")
                current = header
            else:
                chunks = _force_split_text(current, max_chars)
                messages.extend(chunks)
                current = header

    if current.strip() and current != header:
        messages.append(current)
    elif not messages:
        messages.append(header)

    return messages


def _force_split_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    chunks = []
    while text:
        if len(text) <= max_chars:
            chunks.append(text)
            break
        split_at = text.rfind("\n", 0, max_chars)
        if split_at <= 0:
            split_at = max_chars
        chunks.append(text[:split_at].rstrip())
        text = text[split_at:].lstrip("\n")

    return chunks


def _save_failed_messages(messages: list[str]) -> None:
    logs_dir = ensure_logs_dir()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = logs_dir / f"telegram_failed_{timestamp}.txt"

    with open(path, "w", encoding="utf-8") as f:
        for i, msg in enumerate(messages, 1):
            f.write(f"===== Message {i}/{len(messages)} =====\n")
            f.write(msg)
            f.write("\n\n")

    print(f"실패 메시지 저장: {path}")


def send_telegram_messages(messages: list[str]) -> None:
    if not messages:
        print("전송할 메시지가 없습니다")
        return

    sleep_sec = CONFIG["telegram_sleep_seconds"]
    failed: list[str] = []

    for i, message in enumerate(messages):
        print(f"텔레그램 전송 ({i + 1}/{len(messages)}, {len(message)}자)...")
        success = send_telegram_message(message)

        if not success:
            failed.extend(messages[i:])

        if i < len(messages) - 1:
            time.sleep(sleep_sec)

    if failed:
        _save_failed_messages(failed)
        raise RuntimeError(f"텔레그램 전송 실패: {len(failed)}통 미전송")
    else:
        print(f"텔레그램 전송 완료: {len(messages)}통")
