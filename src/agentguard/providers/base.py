"""Shared HTTP transport and normalized provider contracts."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import math
import re
import time
from typing import Protocol, cast

import httpx
from pydantic import JsonValue, ValidationError

from ..domain import Completion, ErrorKind, Failure, InferenceRequest, ProviderName, Quota, Timings, Tool, ToolCall, Usage


class InvalidOutput(ValueError):
    """An assistant payload failed local validation."""

    def __init__(self, message: str, *, code: str = "invalid_model_output") -> None:
        super().__init__(message)
        self.code = code


class InvalidEnvelope(ValueError):
    """The provider response envelope could not be decoded."""


@dataclass(frozen=True, slots=True)
class ProviderReply:
    timings: Timings
    response: Completion | None = None
    error: Failure | None = None
    usage: Usage | None = None
    quota: Quota | None = None


class Provider(Protocol):
    name: ProviderName

    async def discover(self) -> set[str] | None: ...

    async def infer(self, request: InferenceRequest) -> ProviderReply: ...


def unique_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("duplicate JSON object key")
    return result


def reject_constant(_: str) -> None:
    raise ValueError("nonfinite JSON constant")


def finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite JSON number")
    return number


def decode_json(raw: str | bytes) -> JsonValue:
    return cast(JsonValue, json.loads(raw, object_pairs_hook=unique_pairs,
                                     parse_constant=reject_constant, parse_float=finite_float))


def object_value(value: JsonValue) -> dict[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def text_value(value: JsonValue) -> str | None:
    return value if isinstance(value, str) else None


def counter(value: JsonValue) -> int | None:
    return value if type(value) is int and 0 <= value <= 1_000_000_000 else None


def milliseconds(value: JsonValue, factor: float) -> float | None:
    if type(value) in (int, float) and 0 <= value <= 2**63 - 1:
        return round(value * factor, 3)
    return None


def usage_counts(inputs: JsonValue, outputs: JsonValue, reasoning: JsonValue = None,
                 total: JsonValue = None) -> Usage | None:
    input_tokens, output_tokens, reasoning_tokens, total_tokens = map(counter, (inputs, outputs, reasoning, total))
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens
    if all(value is None for value in (input_tokens, output_tokens, reasoning_tokens, total_tokens)):
        return None
    return Usage(input_tokens=input_tokens, output_tokens=output_tokens, reasoning_tokens=reasoning_tokens,
                 total_tokens=total_tokens)


def tool_definitions(tools: list[Tool]) -> list[dict[str, JsonValue]]:
    return [{"type": "function", "function": cast(dict[str, JsonValue], tool.model_dump(exclude_none=True))}
            for tool in tools]


def completion(message: dict[str, JsonValue], finish_reason: JsonValue) -> Completion:
    content = message.get("content")
    calls = message.get("tool_calls")
    if (content is not None and not isinstance(content, str)) or (calls is not None and not isinstance(calls, list)):
        raise InvalidOutput("assistant payload had incorrect types")
    normalized: list[ToolCall] = []
    for call in calls or []:
        wire = object_value(call)
        function = object_value(wire.get("function"))
        name = text_value(function.get("name"))
        arguments = function.get("arguments")
        try:
            if isinstance(arguments, str):
                arguments = decode_json(arguments)
        except (ValueError, RecursionError):
            raise InvalidOutput("tool arguments are not valid JSON", code="invalid_tool_arguments") from None
        if not name or not isinstance(arguments, dict):
            raise InvalidOutput("invalid native tool call", code="invalid_tool_arguments")
        normalized.append(ToolCall(id=text_value(wire.get("id")), name=name, arguments=arguments))
    if content is None and not normalized:
        raise InvalidOutput("assistant payload has no content or tool calls")
    reason = text_value(finish_reason)
    known = {"stop", "length", "tool_calls", "content_filter", "function_call"}
    return Completion(content=content, tool_calls=normalized, finish_reason=reason if reason in known else None)


def seconds(value: str | None) -> float | None:
    if not value:
        return None
    if re.fullmatch(r"\d{1,8}(?:\.\d{1,6})?", value):
        return float(value)
    units = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    pattern = r"(\d{1,8}(?:\.\d{1,6})?)(ms|h|m|s)"
    if re.fullmatch(f"(?:{pattern})+", value):
        return sum(float(count) * units[unit] for count, unit in re.findall(pattern, value))
    return None


def quota_headers(headers: httpx.Headers) -> Quota | None:
    def integer(name: str) -> int | None:
        value = headers.get(f"x-ratelimit-{name}", "")
        return int(value) if re.fullmatch(r"[0-9]{1,12}", value) else None

    retry_header = headers.get("retry-after")
    retry_seconds = seconds(retry_header)
    if retry_seconds is None and retry_header:
        try:
            retry_at = parsedate_to_datetime(retry_header)
            retry_seconds = max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    quota = Quota(requests_per_day=integer("limit-requests"), tokens_per_minute=integer("limit-tokens"),
                  remaining_requests=integer("remaining-requests"), remaining_tokens=integer("remaining-tokens"),
                  request_reset_seconds=seconds(headers.get("x-ratelimit-reset-requests")),
                  token_reset_seconds=seconds(headers.get("x-ratelimit-reset-tokens")),
                  retry_after_seconds=retry_seconds)
    return quota if any(value is not None for value in quota.model_dump().values()) else None


def classify_error(status: int, data: dict[str, JsonValue]) -> Failure:
    error = object_value(data.get("error"))
    code = text_value(error.get("code"))
    if status == 402 or code in {"blocked_api_access", "billing_error", "payment_required"}:
        return Failure(kind=ErrorKind.PROVIDER, code="billing_restricted", message="Provider billing restriction.", upstream_status=status)
    if status == 429 or code == "rate_limit_exceeded":
        return Failure(kind=ErrorKind.PROVIDER, code="rate_limited", message="Provider quota was exceeded.", upstream_status=status)
    if code in {"tool_use_failed", "json_validate_failed"}:
        message = "Provider rejected model-generated tool calls." if code == "tool_use_failed" else "Provider rejected model-generated JSON."
        return Failure(kind=ErrorKind.MODEL_VALIDATION, code=code, message=message, upstream_status=status)
    if status in {401, 403}:
        return Failure(kind=ErrorKind.PROVIDER, code="access_denied", message="Provider rejected access.", upstream_status=status)
    if status == 404 or code in {"model_not_found", "model_decommissioned"}:
        return Failure(kind=ErrorKind.PROVIDER, code="model_unavailable", message="The requested model is unavailable.", upstream_status=status)
    if status >= 500:
        return Failure(kind=ErrorKind.PROVIDER, code="upstream_failure", message="Provider service error.", upstream_status=status)
    return Failure(kind=ErrorKind.PROVIDER, code="request_rejected", message="Provider rejected the request.", upstream_status=status)


class HttpProvider:
    name: ProviderName
    catalog_path: str
    inference_path: str

    def __init__(self, client: httpx.AsyncClient, timeout: float) -> None:
        self.client = client
        self.timeout = timeout

    async def discover(self) -> set[str] | None:
        try:
            async with asyncio.timeout(self.timeout):
                response = await self.client.get(self.catalog_path)
            if response.is_success:
                return self.catalog(object_value(decode_json(response.content)))
        except (TimeoutError, httpx.HTTPError, ValueError, RecursionError):
            pass
        return None

    async def infer(self, request: InferenceRequest) -> ProviderReply:
        started = time.perf_counter()
        try:
            async with asyncio.timeout(self.timeout):
                response = await self.client.post(self.inference_path, json=self.payload(request))
        except (TimeoutError, httpx.TimeoutException):
            return self.transport_failure(started, "timeout", "Provider request timed out.")
        except httpx.HTTPError:
            return self.transport_failure(started, "connection_error", "Provider connection failed.")

        elapsed = round((time.perf_counter() - started) * 1000, 3)
        quota = quota_headers(response.headers)
        try:
            payload = object_value(decode_json(response.content))
        except (ValueError, RecursionError):
            payload = {}
        timings = self.timings(payload, elapsed)
        usage = self.usage(payload)
        if not response.is_success:
            return ProviderReply(timings, error=classify_error(response.status_code, payload), usage=usage, quota=quota)
        try:
            if payload.get("model") != request.model:
                raise InvalidEnvelope("missing or unexpected model identifier")
            output = self.completion(payload)
        except (InvalidOutput, ValidationError) as invalid:
            code = invalid.code if isinstance(invalid, InvalidOutput) else "invalid_model_output"
            error = Failure(kind=ErrorKind.MODEL_VALIDATION, code=code,
                            message="Assistant output could not be normalized.", upstream_status=response.status_code)
            return ProviderReply(timings, error=error, usage=usage, quota=quota)
        except InvalidEnvelope:
            error = Failure(kind=ErrorKind.PROVIDER, code="invalid_response",
                            message="Provider returned an invalid response envelope.", upstream_status=response.status_code)
            return ProviderReply(timings, error=error, usage=usage, quota=quota)
        return ProviderReply(timings, response=output, usage=usage, quota=quota)

    @staticmethod
    def transport_failure(started: float, code: str, message: str) -> ProviderReply:
        return ProviderReply(Timings(client_ms=round((time.perf_counter() - started) * 1000, 3)),
                             error=Failure(kind=ErrorKind.PROVIDER, code=code, message=message))

    @staticmethod
    def catalog_ids(data: dict[str, JsonValue], key: str, model_key: str) -> set[str] | None:
        models = data.get(key)
        if not isinstance(models, list):
            return None
        names = [text_value(object_value(model).get(model_key)) for model in models]
        return {name for name in names if name is not None}

    def catalog(self, data: dict[str, JsonValue]) -> set[str] | None:
        raise NotImplementedError

    def payload(self, request: InferenceRequest) -> dict[str, JsonValue]:
        raise NotImplementedError

    def timings(self, data: dict[str, JsonValue], elapsed: float) -> Timings:
        raise NotImplementedError

    def usage(self, data: dict[str, JsonValue]) -> Usage | None:
        raise NotImplementedError

    def completion(self, data: dict[str, JsonValue]) -> Completion:
        raise NotImplementedError
