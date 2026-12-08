"""Validate public schemas, registered tools, and explicit runtime policy."""

from typing import Literal

from pydantic import JsonValue

from ..domain import Completion, Contract, Schema, Tool, ToolCall
from ..providers.base import decode_json
from .failures import Category, ValidationProblem


class RuntimePolicy(Contract):
    tool_mode: Literal["optional", "required", "forbidden"] = "optional"
    max_tool_calls: int | None = None
    required_text: str | None = None


def parse_json(text: str) -> JsonValue:
    try:
        return decode_json(text)
    except (ValueError, UnicodeError, RecursionError):
        raise ValidationProblem(Category.MALFORMED_JSON) from None


def validate_schema(value: JsonValue, schema: Schema) -> None:
    if not schema.accepts(value):
        raise ValidationProblem(Category.SCHEMA_VIOLATION)


def validate_call(call: ToolCall, registered: dict[str, Tool]) -> None:
    tool = registered.get(call.name)
    if tool is None:
        raise ValidationProblem(Category.UNKNOWN_TOOL)
    expected = set(tool.parameters.required or [])
    if expected - call.arguments.keys():
        raise ValidationProblem(Category.MISSING_TOOL_ARGUMENTS)
    if call.arguments.keys() - expected:
        raise ValidationProblem(Category.UNEXPECTED_TOOL_ARGUMENTS)
    if not tool.parameters.accepts(call.arguments):
        raise ValidationProblem(Category.INVALID_TOOL_ARGUMENTS)


def inspect(output: Completion, tools: list[Tool], schema: Schema | None = None,
            policy: RuntimePolicy = RuntimePolicy()) -> Completion:
    calls = output.tool_calls
    if calls and (policy.tool_mode == "forbidden" or schema is not None or not tools):
        raise ValidationProblem(Category.UNEXPECTED_TOOL_CALL)
    if not calls and policy.tool_mode == "required":
        raise ValidationProblem(Category.MISSING_REQUIRED_TOOL_CALL)
    if policy.max_tool_calls is not None and len(calls) > policy.max_tool_calls:
        raise ValidationProblem(Category.WORKFLOW_CONSTRAINT_VIOLATION)
    if policy.required_text is not None and (output.content or "").strip() != policy.required_text:
        raise ValidationProblem(Category.INSTRUCTION_VIOLATION)
    registered = {tool.name: tool for tool in tools}
    for call in calls:
        validate_call(call, registered)
    if schema is not None:
        structured = parse_json(output.content or "")
        validate_schema(structured, schema)
        return output.model_copy(update={"structured": structured})
    return output
