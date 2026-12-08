"""Local Ollama chat and tag discovery."""

from typing import cast

from pydantic import JsonValue

from ..domain import Completion, InferenceRequest, ProviderName, Timings, Usage
from ..registry import POOL
from .base import HttpProvider, InvalidEnvelope, completion, milliseconds, object_value, tool_definitions, usage_counts


class OllamaProvider(HttpProvider):
    name = ProviderName.OLLAMA
    catalog_path = "/api/tags"
    inference_path = "/api/chat"

    def catalog(self, data: dict[str, JsonValue]) -> set[str] | None:
        return self.catalog_ids(data, "models", "name")

    def payload(self, request: InferenceRequest) -> dict[str, JsonValue]:
        payload: dict[str, JsonValue] = {
            "model": request.model, "messages": [message.model_dump() for message in request.messages],
            "stream": False, "options": {
                "temperature": request.temperature, "seed": request.seed,
                "num_predict": request.max_output_tokens, "num_ctx": POOL[request.model].model.context_tokens,
            },
        }
        if request.tools:
            payload["tools"] = cast(list[JsonValue], tool_definitions(request.tools))
        if request.json_schema is not None:
            payload["format"] = request.json_schema.model_dump(exclude_none=True)
        return payload

    def timings(self, data: dict[str, JsonValue], elapsed: float) -> Timings:
        return Timings(client_ms=elapsed, provider_ms=milliseconds(data.get("total_duration"), 1e-6),
                       load_ms=milliseconds(data.get("load_duration"), 1e-6),
                       prompt_ms=milliseconds(data.get("prompt_eval_duration"), 1e-6),
                       generation_ms=milliseconds(data.get("eval_duration"), 1e-6))

    def usage(self, data: dict[str, JsonValue]) -> Usage | None:
        return usage_counts(data.get("prompt_eval_count"), data.get("eval_count"))

    def completion(self, data: dict[str, JsonValue]) -> Completion:
        message = object_value(data.get("message"))
        if not message or data.get("done") is not True:
            raise InvalidEnvelope("missing complete assistant message")
        reason = "tool_calls" if message.get("tool_calls") and data.get("done_reason") == "stop" else data.get("done_reason")
        return completion(message, reason)
