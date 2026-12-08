"""Provider-independent contracts used by the core, API, CLI, and traces."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


class ProviderName(StrEnum):
    GROQ = "groq"
    OLLAMA = "ollama"


Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]


class Schema(Contract):
    """The JSON Schema subset supported uniformly by both adapters."""

    type: Literal["object", "array", "string", "integer", "number", "boolean", "null"]
    properties: dict[Name, "Schema"] | None = Field(default=None, max_length=32)
    required: list[Name] | None = Field(default=None, max_length=32)
    additionalProperties: Literal[False] | None = None
    items: "Schema | None" = None

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        object_fields = (self.properties, self.required, self.additionalProperties)
        if self.type == "object":
            if any(field is None for field in object_fields) or self.items is not None:
                raise ValueError("objects require properties, required, and additionalProperties=false")
            properties, required = self.properties, self.required
            assert properties is not None and required is not None
            if set(properties) != set(required) or len(properties) != len(required):
                raise ValueError("required must list each declared property exactly once")
        elif any(field is not None for field in object_fields):
            raise ValueError("object schema keywords need an object type")
        elif (self.type == "array") != (self.items is not None):
            raise ValueError("items is required for arrays and valid only on arrays")
        return self

    def accepts(self, value: JsonValue) -> bool:
        if self.type == "object":
            assert self.properties is not None
            return isinstance(value, dict) and value.keys() == self.properties.keys() and all(
                schema.accepts(value[name]) for name, schema in self.properties.items()
            )
        if self.type == "array":
            assert self.items is not None
            return isinstance(value, list) and all(self.items.accepts(item) for item in value)
        types = {"integer": (int,), "number": (int, float), "boolean": (bool,),
                 "string": (str,), "null": (type(None),)}
        return type(value) in types[self.type]


class Tool(Contract):
    name: Name
    description: str = Field(min_length=1, max_length=1000)
    parameters: Schema

    @model_validator(mode="after")
    def require_object(self) -> Self:
        if self.parameters.type != "object":
            raise ValueError("tool parameters must be an object")
        return self


class Message(Contract):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=12_000)


class InferenceRequest(Contract):
    model: str = Field(min_length=1, max_length=120)
    messages: list[Message] = Field(min_length=1, max_length=16)
    max_output_tokens: int = Field(default=128, ge=1, le=512)
    temperature: float = Field(default=0.0, ge=0, le=1)
    seed: int = Field(default=7, ge=0, le=2**31 - 1)
    json_schema: Schema | None = None
    tools: list[Tool] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_mode(self) -> Self:
        if self.tools and self.json_schema is not None:
            raise ValueError("choose one of tools and json_schema")
        if self.json_schema is not None and self.json_schema.type != "object":
            raise ValueError("the response schema must be an object")
        if len({tool.name for tool in self.tools}) != len(self.tools):
            raise ValueError("tool names must be unique")
        if not any(message.role == "user" for message in self.messages):
            raise ValueError("a user message is required")
        return self


class Usage(Contract):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class Timings(Contract):
    client_ms: float = Field(ge=0)
    provider_ms: float | None = Field(default=None, ge=0)
    queue_ms: float | None = Field(default=None, ge=0)
    load_ms: float | None = Field(default=None, ge=0)
    prompt_ms: float | None = Field(default=None, ge=0)
    generation_ms: float | None = Field(default=None, ge=0)


class Quota(Contract):
    requests_per_day: int | None = Field(default=None, ge=0)
    tokens_per_minute: int | None = Field(default=None, ge=0)
    remaining_requests: int | None = Field(default=None, ge=0)
    remaining_tokens: int | None = Field(default=None, ge=0)
    request_reset_seconds: float | None = Field(default=None, ge=0)
    token_reset_seconds: float | None = Field(default=None, ge=0)
    retry_after_seconds: float | None = Field(default=None, ge=0)


class Cost(Contract):
    actual_spend_inr: Decimal = Decimal("0")
    estimated_equivalent_usd: Decimal | None = None


class ToolCall(Contract):
    id: str | None = None
    name: str
    arguments: dict[str, JsonValue]


class ErrorKind(StrEnum):
    REQUEST = "request"
    PROTECTION = "protection"
    PROVIDER = "provider"
    MODEL_VALIDATION = "model_validation"
    STORAGE = "storage"


class Failure(Contract):
    kind: ErrorKind
    code: str
    message: str
    upstream_status: int | None = None


class Completion(Contract):
    content: str | None = None
    structured: dict[str, JsonValue] | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    finish_reason: str | None = None


class InferenceResult(Contract):
    trace_id: UUID
    model: str | None
    provider: ProviderName | None
    status: Literal["success", "error"]
    response: Completion | None = None
    error: Failure | None = None
    usage: Usage | None = None
    timings: Timings | None = None
    quota: Quota | None = None
    cost: Cost


class Trace(Contract):
    trace_id: UUID
    started_at: datetime
    elapsed_ms: float
    model: str | None
    provider: ProviderName | None
    outcome: Literal["started", "success", "error"]
    provider_attempted: bool = False
    error: Failure | None = None
    usage: Usage | None = None
    timings: Timings | None = None
    quota: Quota | None = None
    cost: Cost = Cost()
