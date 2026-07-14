from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import requests

from news_crawler.logger import PipelineLogger
from news_crawler.settings import Settings
from news_crawler.storage import save_json

_RETRYABLE_STATUS = {429, 500, 502, 503}
_last_request_at: float = 0.0


@dataclass
class AIUsageRequest:
    step: str
    category: str = ""
    article_count: int = 0
    input_chars: int = 0
    max_output_tokens: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    status: str = "success"
    error: str | None = None


@dataclass
class AIBudgetTracker:
    settings: Settings
    logger: PipelineLogger
    total_ai_calls: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_tokens: int = 0
    total_input_chars: int = 0  # 관측용 (하드 게이트 아님)
    requests: list[AIUsageRequest] = field(default_factory=list)
    budget_exceeded: bool = False
    quota_exceeded: bool = False

    def can_call(self) -> bool:
        """일일 호출 횟수·이미 초과 플래그만 사전 검사한다."""
        if self.budget_exceeded or self.quota_exceeded:
            return False
        return self.total_ai_calls + 1 <= self.settings.max_daily_ai_calls

    def log_budget_status(self) -> None:
        s = self.settings
        self.logger.info(
            f"[AI Budget] calls {self.total_ai_calls}/{s.max_daily_ai_calls}, "
            f"tokens {self.total_tokens}/{s.max_daily_ai_total_tokens}"
        )

    def mark_exceeded(self) -> None:
        if not self.budget_exceeded:
            self.budget_exceeded = True
            self.logger.info("[AI Budget Exceeded] AI 일일 호출/토큰 한도 초과, fallback 반환")

    def mark_quota_exceeded(self) -> None:
        if not self.quota_exceeded:
            self.quota_exceeded = True
            self.logger.info("[AI Quota Exceeded] OpenAI 계정 쿼터 초과, 이후 AI 호출 스킵")

    def record_request(self, req: AIUsageRequest) -> None:
        self.requests.append(req)
        self.total_ai_calls += 1
        self.total_input_chars += req.input_chars
        if req.prompt_tokens is not None:
            self.total_prompt_tokens += req.prompt_tokens
        if req.completion_tokens is not None:
            self.total_completion_tokens += req.completion_tokens
        if req.total_tokens is not None:
            self.total_tokens += req.total_tokens
            if self.total_tokens > self.settings.max_daily_ai_total_tokens:
                self.mark_exceeded()
        self.log_budget_status()

    def save(self) -> None:
        payload = {
            "date": self.settings.search_date,
            "total_ai_calls": self.total_ai_calls,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_tokens": self.total_tokens,
            "total_input_chars": self.total_input_chars,
            "requests": [
                {
                    "step": r.step,
                    "category": r.category,
                    "article_count": r.article_count,
                    "input_chars": r.input_chars,
                    "max_output_tokens": r.max_output_tokens,
                    "prompt_tokens": r.prompt_tokens,
                    "completion_tokens": r.completion_tokens,
                    "total_tokens": r.total_tokens,
                    "status": r.status,
                    **({"error": r.error} if r.error else {}),
                }
                for r in self.requests
            ],
        }
        save_json(payload, self.settings, "ai_usage.json", self.logger)


def truncate_at_sentence(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    chunk = text[:max_chars]
    last_break = max(chunk.rfind("."), chunk.rfind("。"), chunk.rfind("\n"))
    if last_break > max_chars // 2:
        return chunk[: last_break + 1].strip()
    return chunk.strip()


def build_chat_payload(
    settings: Settings,
    system_prompt: str,
    user_prompt: str,
    max_output_tokens: int,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": settings.openai_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": settings.openai_temperature,
        "max_tokens": max_output_tokens,
    }
    return payload


def extract_json_content(content: str) -> Any:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def _wait_min_interval(settings: Settings) -> None:
    global _last_request_at
    elapsed = time.monotonic() - _last_request_at
    remain = settings.openai_min_interval_sec - elapsed
    if remain > 0:
        time.sleep(remain)


def _mark_request_sent() -> None:
    global _last_request_at
    _last_request_at = time.monotonic()


def _parse_error_body(response: requests.Response) -> tuple[str, str]:
    """Returns (error_code, short_message)."""
    try:
        data = response.json()
        err = data.get("error") or {}
        code = str(err.get("code") or err.get("type") or "").strip()
        message = str(err.get("message") or "").strip()
        return code, message[:200]
    except (ValueError, TypeError, AttributeError):
        return "", (response.text or "")[:200]


def _is_quota_error(code: str, message: str) -> bool:
    blob = f"{code} {message}".lower()
    return "insufficient_quota" in blob or "exceeded your current quota" in blob


def _retry_after_seconds(response: requests.Response, attempt: int, settings: Settings) -> float:
    header = response.headers.get("Retry-After") or response.headers.get("retry-after")
    if header:
        try:
            return min(float(header), settings.openai_backoff_max_sec)
        except ValueError:
            pass
    delay = settings.openai_backoff_base_sec * (2**attempt)
    return min(delay, settings.openai_backoff_max_sec)


def chat_completion(
    settings: Settings,
    tracker: AIBudgetTracker,
    *,
    step: str,
    system_prompt: str,
    user_prompt: str,
    max_output_tokens: int,
    category: str = "",
    article_count: int = 0,
) -> tuple[str | None, str | None]:
    """OpenAI chat completion with pacing, Retry-After/backoff, and logical CALLS accounting.

    CALLS: 논리 요청당 1회만 산입 (중간 429 재시도는 미차감).
    TOTAL_TOKENS: 성공 응답 usage만 합산.
    """
    if not settings.openai_api_key:
        return None, "missing_api_key"

    if not tracker.can_call():
        if tracker.quota_exceeded:
            return None, "quota_exceeded"
        tracker.mark_exceeded()
        return None, "budget_exceeded"

    input_chars = len(system_prompt) + len(user_prompt)
    max_attempts = max(1, settings.openai_max_retries)
    last_error = "unknown_error"

    for attempt in range(max_attempts):
        _wait_min_interval(settings)
        try:
            response = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json=build_chat_payload(settings, system_prompt, user_prompt, max_output_tokens),
                timeout=settings.openai_timeout,
            )
            _mark_request_sent()

            if response.status_code == 200:
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                usage = data.get("usage") or {}
                tracker.record_request(
                    AIUsageRequest(
                        step=step,
                        category=category,
                        article_count=article_count,
                        input_chars=input_chars,
                        max_output_tokens=max_output_tokens,
                        prompt_tokens=usage.get("prompt_tokens"),
                        completion_tokens=usage.get("completion_tokens"),
                        total_tokens=usage.get("total_tokens"),
                        status="success",
                    )
                )
                return content, None

            code, message = _parse_error_body(response)
            last_error = f"http_{response.status_code}"
            if message:
                last_error = f"{last_error}:{code or 'error'}:{message[:80]}"

            if response.status_code == 429 and _is_quota_error(code, message):
                tracker.logger.info(
                    f"[AI] quota_exceeded step={step} category={category} msg={message[:120]}"
                )
                tracker.record_request(
                    AIUsageRequest(
                        step=step,
                        category=category,
                        article_count=article_count,
                        input_chars=input_chars,
                        max_output_tokens=max_output_tokens,
                        status="error",
                        error="quota_exceeded",
                    )
                )
                tracker.mark_quota_exceeded()
                return None, "quota_exceeded"

            retryable = response.status_code in _RETRYABLE_STATUS
            more_attempts = attempt + 1 < max_attempts
            if retryable and more_attempts:
                wait_sec = _retry_after_seconds(response, attempt, settings)
                tracker.logger.info(
                    f"[AI] retryable http_{response.status_code} step={step} "
                    f"category={category} attempt={attempt + 1}/{max_attempts} "
                    f"sleep={wait_sec:.1f}s code={code or '-'} msg={message[:80]}"
                )
                time.sleep(wait_sec)
                continue

            tracker.record_request(
                AIUsageRequest(
                    step=step,
                    category=category,
                    article_count=article_count,
                    input_chars=input_chars,
                    max_output_tokens=max_output_tokens,
                    status="error",
                    error=last_error if response.status_code != 429 else "http_429",
                )
            )
            return None, "http_429" if response.status_code == 429 else last_error

        except (requests.RequestException, KeyError, IndexError, json.JSONDecodeError) as exc:
            last_error = str(exc)[:120]
            more_attempts = attempt + 1 < max_attempts
            if more_attempts:
                wait_sec = min(
                    settings.openai_backoff_base_sec * (2**attempt),
                    settings.openai_backoff_max_sec,
                )
                tracker.logger.info(
                    f"[AI] request error step={step} category={category} "
                    f"attempt={attempt + 1}/{max_attempts} sleep={wait_sec:.1f}s err={last_error}"
                )
                time.sleep(wait_sec)
                continue

            tracker.record_request(
                AIUsageRequest(
                    step=step,
                    category=category,
                    article_count=article_count,
                    input_chars=input_chars,
                    max_output_tokens=max_output_tokens,
                    status="error",
                    error=last_error,
                )
            )
            return None, last_error

    tracker.record_request(
        AIUsageRequest(
            step=step,
            category=category,
            article_count=article_count,
            input_chars=input_chars,
            max_output_tokens=max_output_tokens,
            status="error",
            error=last_error,
        )
    )
    return None, last_error
