"""LLM access with automatic fallback: Groq models first, then Gemini models.

Like a shop with several cashiers: if one is busy (rate limit), broken
(error) or slow (timeout), the request moves to the next one at once.
Every attempt is written to the trace, so the switch is visible.
Both providers speak the OpenAI chat-completions format.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

import httpx

from .. import config
from .tracing import Tracer

# model -> unix time until which we skip it (set after a 429 rate limit)
_cooldown: dict[str, float] = {}
_transport: httpx.BaseTransport | None = None  # tests inject a mock transport here


def set_transport(transport: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = transport
    _cooldown.clear()


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: float


class LLMUnavailable(Exception):
    """Raised when every configured model failed or no key is set."""


def chain() -> list[tuple[str, str, str, str]]:
    """(provider, model, url, key) in the order they will be tried."""
    out = []
    if config.GROQ_API_KEY:
        out += [("groq", m, config.GROQ_URL, config.GROQ_API_KEY) for m in config.GROQ_MODELS]
    if config.GEMINI_API_KEY:
        out += [("gemini", m, config.GEMINI_URL, config.GEMINI_API_KEY) for m in config.GEMINI_MODELS]
    return out


def is_available() -> bool:
    return config.LLM_ENABLED and bool(chain())


def complete(messages: list[dict], tracer: Tracer, *, purpose: str,
             max_tokens: int = 400, temperature: float = 0.1) -> LLMResult:
    if not config.LLM_ENABLED or not chain():
        tracer.add("llm", purpose, "No LLM key configured: using rule-based fallback", status="skipped")
        raise LLMUnavailable("no llm configured")

    deadline = time.monotonic() + config.LLM_TOTAL_BUDGET_SECONDS
    with httpx.Client(timeout=config.LLM_TIMEOUT_SECONDS, transport=_transport) as client:
        for provider, model, url, key in chain():
            remaining = deadline - time.monotonic()
            if remaining < 1.0:
                tracer.add("llm", purpose, "time budget used up: stopping the chain", status="skipped")
                break
            until = _cooldown.get(model, 0)
            if until > time.time():
                tracer.add("llm", purpose, f"{provider}/{model} cooling down after rate limit",
                           status="skipped", model=model)
                continue
            t0 = time.perf_counter()
            try:
                body = {"model": model, "messages": messages, "temperature": temperature,
                        "max_tokens": max_tokens}
                if provider == "groq" and ("gpt-oss" in model or "qwen3" in model):
                    body["reasoning_effort"] = "low"
                    body["max_tokens"] = max_tokens + 400
                resp = client.post(url, headers={"Authorization": f"Bearer {key}"}, json=body,
                                   timeout=min(config.LLM_TIMEOUT_SECONDS, remaining))
                if resp.status_code == 404 and provider == "gemini" and not model.startswith("models/"):
                    body["model"] = "models/" + model  # some Gemini endpoints want the full resource name
                    resp = client.post(url, headers={"Authorization": f"Bearer {key}"}, json=body,
                                       timeout=min(config.LLM_TIMEOUT_SECONDS, max(remaining - 1, 1)))
                ms = (time.perf_counter() - t0) * 1000
                if resp.status_code == 429:
                    retry = _retry_after(resp)
                    _cooldown[model] = time.time() + retry
                    tracer.add("llm", purpose, f"{provider}/{model} rate limited (429), switching",
                               status="fallback", latency_ms=ms, model=model)
                    continue
                if resp.status_code >= 400:
                    tracer.add("llm", purpose, f"{provider}/{model} HTTP {resp.status_code}, switching",
                               status="fallback", latency_ms=ms, model=model)
                    continue
                data = resp.json()
                text = (data["choices"][0]["message"].get("content") or "").strip()
                if not text:
                    tracer.add("llm", purpose, f"{provider}/{model} empty reply, switching",
                               status="fallback", latency_ms=ms, model=model)
                    continue
                usage = data.get("usage") or {}
                result = LLMResult(text, provider, model, int(usage.get("prompt_tokens") or 0),
                                   int(usage.get("completion_tokens") or 0), ms)
                tracer.add("llm", purpose, f"answered by {provider}/{model}", latency_ms=ms,
                           model=model, tokens_in=result.tokens_in, tokens_out=result.tokens_out)
                return result
            except httpx.TimeoutException:
                _cooldown[model] = time.time() + 30  # a slow model is skipped for 30 s
                tracer.add("llm", purpose, f"{provider}/{model} timed out, switching", status="fallback",
                           latency_ms=(time.perf_counter() - t0) * 1000, model=model)
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
                tracer.add("llm", purpose, f"{provider}/{model} failed ({type(exc).__name__}), switching",
                           status="fallback", latency_ms=(time.perf_counter() - t0) * 1000, model=model)
    tracer.add("llm", purpose, "All models unavailable: using rule-based fallback", status="skipped")
    raise LLMUnavailable("all models failed")


def complete_json(messages: list[dict], tracer: Tracer, *, purpose: str, max_tokens: int = 300) -> dict:
    """Ask for JSON and parse it robustly (models sometimes wrap it in ``` fences)."""
    result = complete(messages, tracer, purpose=purpose, max_tokens=max_tokens, temperature=0)
    parsed = parse_json(result.text)
    if parsed is None:
        tracer.add("llm", purpose, "model reply was not valid JSON: using rule-based fallback",
                   status="fallback", model=result.model)
        raise LLMUnavailable("bad json")
    return parsed


def parse_json(text: str) -> dict | None:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    for candidate in (text, *re.findall(r"\{.*\}", text, flags=re.S)):
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
        except ValueError:
            continue
    return None


def _retry_after(resp: httpx.Response) -> float:
    try:
        return min(max(float(resp.headers.get("retry-after", "20")), 5.0), 120.0)
    except ValueError:
        return 20.0


def plain_text(text: str) -> str:
    """Remove markdown (headings, bullets, bold, hashtags) so replies read like a person wrote them."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)          # headings
    text = re.sub(r"(?m)^\s*[-*•]\s+", "", text)               # bullets
    text = re.sub(r"(?m)^\s*\d+[.)]\s+", "", text)             # numbered lists
    text = re.sub(r"\*\*|__|`", "", text)                       # bold / code marks
    text = re.sub(r"(?<!\w)#(\w+)", r"\1", text)                 # hashtags
    text = re.sub(r"\s*\n\s*", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()
