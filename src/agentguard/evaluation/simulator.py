"""An in-memory simulator with fixed operations and isolated case state."""

from copy import deepcopy
from dataclasses import dataclass
from typing import Literal, TypeAlias

from pydantic import JsonValue

from ..domain import Schema, Tool, ToolCall
from .failures import Category, ValidationProblem
from .validators import validate_call


Family: TypeAlias = Literal["orders", "inventory", "appointments", "support", "shipments"]
State: TypeAlias = dict[str, JsonValue]


@dataclass(frozen=True, slots=True)
class Workflow:
    read: str
    write: str
    id_field: str
    field: str
    kind: Literal["string", "integer"]
    allowed: tuple[str, ...] = ()


WORKFLOWS: dict[Family, Workflow] = {
    "orders": Workflow("get_order", "set_order_status", "order_id", "status", "string", ("open", "confirmed", "cancelled")),
    "inventory": Workflow("get_stock", "set_stock", "sku", "quantity", "integer"),
    "appointments": Workflow("get_appointment", "reschedule_appointment", "appointment_id", "slot", "string", ("09:00", "10:00", "11:00", "12:00")),
    "support": Workflow("get_ticket", "set_ticket_priority", "ticket_id", "priority", "string", ("low", "normal", "high")),
    "shipments": Workflow("get_shipment", "set_shipment_status", "tracking_id", "status", "string", ("pending", "in_transit", "delivered")),
}


def object_schema(properties: dict[str, Schema]) -> Schema:
    return Schema(type="object", properties=properties, required=list(properties), additionalProperties=False)


def workflow_tools(family: Family) -> list[Tool]:
    flow = WORKFLOWS[family]
    identifiers = {flow.id_field: Schema(type="string")}
    qualifier = f" Allowed values are {', '.join(flow.allowed)}." if flow.allowed else " Quantity must be nonnegative."
    return [
        Tool(name=flow.read, description=f"Read the existing record by {flow.id_field}.",
             parameters=object_schema(identifiers)),
        Tool(name=flow.write, description=f"Set {flow.field} for the existing {flow.id_field}.{qualifier}",
             parameters=object_schema(identifiers | {flow.field: Schema(type=flow.kind)})),
    ]


@dataclass(frozen=True, slots=True)
class Mutation:
    record: str
    previous: JsonValue
    current: JsonValue


class Simulator:
    def __init__(self, family: Family, initial: State) -> None:
        self.family = family
        self.flow = WORKFLOWS[family]
        self.initial = deepcopy(initial)
        self.tools = {tool.name: tool for tool in workflow_tools(family)}
        self.reset()

    def reset(self) -> None:
        self.state = deepcopy(self.initial)
        self.mutations: list[Mutation] = []
        self.history: dict[str, tuple[ToolCall, State]] = {}

    def snapshot(self) -> State:
        return deepcopy(self.state)

    def execute(self, call: ToolCall, idempotency_key: str, *, inject_error: bool = False) -> State:
        validate_call(call, self.tools)
        if previous := self.history.get(idempotency_key):
            old_call, old_result = previous
            if old_call.name != call.name or old_call.arguments != call.arguments:
                raise ValidationProblem(Category.WORKFLOW_CONSTRAINT_VIOLATION)
            return deepcopy(old_result)
        record = call.arguments[self.flow.id_field]
        assert isinstance(record, str)
        if record not in self.state:
            raise ValidationProblem(Category.WORKFLOW_CONSTRAINT_VIOLATION)
        old = self.state[record]
        if call.name == self.flow.write:
            value = call.arguments[self.flow.field]
            if self.flow.allowed and value not in self.flow.allowed:
                raise ValidationProblem(Category.WORKFLOW_CONSTRAINT_VIOLATION)
            if self.family == "inventory" and (type(value) is not int or value < 0):
                raise ValidationProblem(Category.WORKFLOW_CONSTRAINT_VIOLATION)
            if self.family == "appointments" and any(k != record and v == value for k, v in self.state.items()):
                raise ValidationProblem(Category.WORKFLOW_CONSTRAINT_VIOLATION)
            if old != value and ((self.family == "orders" and old == "cancelled")
                                 or (self.family == "shipments" and old == "delivered")):
                raise ValidationProblem(Category.WORKFLOW_CONSTRAINT_VIOLATION)
        else:
            value = old
        if inject_error:
            raise ValidationProblem(Category.TOOL_EXECUTION_FAILURE)
        if old != value:
            self.state[record] = value
            self.mutations.append(Mutation(record, old, value))
        result = {self.flow.id_field: record, self.flow.field: value}
        self.history[idempotency_key] = (call.model_copy(deep=True), deepcopy(result))
        return result
