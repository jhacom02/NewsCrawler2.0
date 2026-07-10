from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import requests

from logger import PipelineLogger
from settings import Settings
from storage import save_json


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
    total_input_chars: int = 0
    total_output_tokens_requested: int = 0
    requests: list[AIUsageRequest] = field(default_factory=list)
    budget_exceeded: bool = False

    def can_call(self, input_chars: int, max_output_tokens: int) -> bool:
        if self.budget_exceeded:
            return False
        next_calls = self.total_ai_calls + 1
        next_input = self.total_input_chars + input_chars
        next_output = self.total_output_tokens_requested + max_output_tokens
        if next_calls > self.settings.max_daily_ai_calls:
            return False
        if next_input > self.settings.max_daily_ai_input_chars:
            return False
        if next_output > self.settings.max_daily_ai_output_tokens:
            return False
        return True

    def log_budget_status(self) -> None:
        s = self.settings
        self.logger.info(
            f"[AI Budget] call {self.total_ai_calls}/{s.max_daily_ai_calls}, "
            f"input_chars {self.total_input_chars}/{s.max_daily_ai_input_chars}, "
            f"output_tokens {self.total_output_tokens_requested}/{s.max_daily_ai_output_tokens}"
        )

    def mark_exceeded(self) -> None:
        if not self.budget_exceeded:
            self.budget_exceeded = True
            self.logger.info("[AI Budget Exceeded] AI 토큰 한도 초과, fallback 반환")

    def record_request(self, req: AIUsageRequest) -> None:
        self.requests.append(req)
        self.total_ai_calls += 1
        self.total_input_chars += req.input_chars
        self.total_output_tokens_requested += req.max_output_tokens
        if req.prompt_tokens is not None:
            self.total_prompt_tokens += req.prompt_tokens
        if req.completion_tokens is not None:
            self.total_completion_tokens += req.completion_tokens
        if req.total_tokens is not None:
            self.total_tokens += req.total_tokens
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
    allow_retry: bool = False,
) -> tuple[str | None, str | None]:
    if not settings.openai_api_key:
        return None, "missing_api_key"

    input_chars = len(system_prompt) + len(user_prompt)
    if not tracker.can_call(input_chars, max_output_tokens):
        tracker.mark_exceeded()
        return None, "budget_exceeded"

    attempts = 2 if allow_retry else 1
    last_error = "unknown_error"

    for attempt in range(attempts):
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
            if response.status_code != 200:
                last_error = f"http_{response.status_code}"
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
                continue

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
        except (requests.RequestException, KeyError, IndexError, json.JSONDecodeError) as exc:
            last_error = str(exc)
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
