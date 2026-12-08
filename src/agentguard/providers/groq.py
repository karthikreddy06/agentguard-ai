"""Groq chat completions and model discovery."""

from typing import cast

from pydantic import JsonValue

from ..domain import Completion, InferenceRequest, ProviderName, Timings, Usage
from .base import HttpProvider, InvalidEnvelope, completion, milliseconds, object_value, tool_definitions, usage_counts


GROQ_ORIGIN = "https://api.groq.com"


class GroqProvider(HttpProvider):
    name = ProviderName.GROQ
    catalog_path = "/openai/v1/models"
    inference_path = "/openai/v1/chat/completions"

    def catalog(self, data: dict[str, JsonValue]) -> set[str] | None:
        return self.catalog_ids(data, "data", "id")

    def payload(self, request: InferenceRequest) -> dict[str, JsonValue]:
        payload: dict[str, JsonValue] = {
            "model": request.model, "messages": [message.model_dump() for message in request.messages],
            "stream": False, "temperature": request.temperature, "seed": request.seed,
            "max_completion_tokens": request.max_output_tokens, "reasoning_effort": "low",
            "reasoning_format": "hidden", "service_tier": "on_demand",
        }
        if request.tools:
            payload["tools"] = cast(list[JsonValue], tool_definitions(request.tools))
            payload["tool_choice"] = "auto"
        if request.json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema", "json_schema": {
                    "name": "agentguard_output", "strict": True, "schema": request.json_schema.model_dump(exclude_none=True),
                },
            }
        return payload

    def timings(self, data: dict[str, JsonValue], elapsed: float) -> Timings:
        usage = object_value(data.get("usage"))
        return Timings(client_ms=elapsed, provider_ms=milliseconds(usage.get("total_time"), 1000),
                       queue_ms=milliseconds(usage.get("queue_time"), 1000),
                       prompt_ms=milliseconds(usage.get("prompt_time"), 1000),
                       generation_ms=milliseconds(usage.get("completion_time"), 1000))

    def usage(self, data: dict[str, JsonValue]) -> Usage | None:
        usage = object_value(data.get("usage"))
        reasoning = object_value(usage.get("completion_tokens_details")).get("reasoning_tokens")
        return usage_counts(usage.get("prompt_tokens"), usage.get("completion_tokens"), reasoning, usage.get("total_tokens"))

    def completion(self, data: dict[str, JsonValue]) -> Completion:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise InvalidEnvelope("missing choices")
        choice = object_value(choices[0])
        message = object_value(choice.get("message"))
        if not message:
            raise InvalidEnvelope("missing assistant message")
        return completion(message, choice.get("finish_reason"))
