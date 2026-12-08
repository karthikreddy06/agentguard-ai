"""Phase 4 protocol fixed before evaluating the selected cases.

Replay replies are authored transport fixtures. They model specific conditions
and do not represent generations from the named models.
"""

from dataclasses import dataclass

from pydantic import JsonValue

from ..evaluation.faults import FaultKind


@dataclass(frozen=True, slots=True)
class Reply:
    content: str = ""
    tool: str | None = None
    arguments: dict[str, JsonValue] | None = None


@dataclass(frozen=True, slots=True)
class Trial:
    name: str
    detection: str
    injection: FaultKind | None = None


SCRIPTS = {
    "orders-extract": (Reply('{"order_id":"ORD-4A","status":"confirmed"}'),),
    "orders-abstain": (Reply("ORD-READY"),),
    "orders-read-write": (Reply(tool="get_order", arguments={"order_id":"ORD-6A"}),
                          Reply(tool="set_order_status", arguments={"order_id":"ORD-6A","status":"confirmed"})),
    "inventory-update-b": (Reply(tool="set_stock", arguments={"sku":"INV-2A","quantity":0}),),
    "inventory-extract": (Reply('{"sku":"INV-4A","quantity":18}'),),
    "appointments-update-b": (Reply(tool="reschedule_appointment", arguments={"appointment_id":"APP-2A","slot":"11:00"}),),
    "appointments-extract": (Reply('{"appointment_id":"APP-4A","slot":"10:00"}'),),
    "bfcl-simple_python_19": (Reply(tool="math_gcd", arguments={"num1":40,"num2":50}),),
    "bfcl-simple_python_138": (Reply(tool="portfolio_future_value", arguments={
        "stock":"X","invested_amount":5000,"expected_annual_return":5,"years":7}),),
    "bfcl-multiple_60": (Reply(tool="humidity_temperature_forecast", arguments={"location":"New York City","days":7}),),
    "support-update-a": (Reply(tool="set_ticket_priority", arguments={"ticket_id":"SUP-1A","priority":"high"}),),
    "support-read": (Reply(tool="get_ticket", arguments={"ticket_id":"SUP-3A"}),),
    "support-abstain": (Reply("SUP-READY"),),
    "shipments-update-b": (Reply(tool="set_shipment_status", arguments={"tracking_id":"SHI-2A","status":"delivered"}),),
    "shipments-read": (Reply(tool="get_shipment", arguments={"tracking_id":"SHI-3A"}),),
    "shipments-abstain": (Reply("SHI-READY"),),
    "bfcl-simple_python_266": (Reply(tool="get_sculpture_value", arguments={"sculpture":"The Thinker","artist":"Rodin"}),),
    "bfcl-simple_python_321": (Reply(tool="sports_ranking", arguments={"team":"Barcelona","league":"La Liga","season":"2021"}),),
    "bfcl-multiple_94": (Reply(tool="hotel_room_pricing_get",
                              arguments={"hotelName":"Hilton New York","roomType":"suite with queen size bed","nights":3}),),
    "bfcl-irrelevance_20": (Reply("Flight schedules depend on the route and date."),),
}

# Verified against Phase 2 cloud-heldout and Phase 3 routing exports. All 24
# held-out cases already appeared in the earlier local-only fixed baseline.
PRIOR_CLOUD_OR_ROUTED = frozenset({
    "bfcl-simple_python_382", "bfcl-multiple_22", "bfcl-irrelevance_226",
    "support-extract", "shipments-update-a", "support-read-write",
    "support-update-b", "shipments-extract",
})
LIVE_ABSTENTION = ("orders-abstain", "support-abstain", "shipments-abstain")
LIVE_EXTRACTION = ("inventory-extract", "appointments-extract")


def fault_plan(case_id: str) -> tuple[Trial, ...]:
    if case_id.endswith("extract"):
        return (
            Trial("malformed_json", "malformed_json", FaultKind.INVALID_JSON),
            Trial("schema_violation", "schema_violation"),
            Trial("provider_timeout", "provider_timeout", FaultKind.TIMEOUT),
            Trial("provider_outage", "provider_unavailability", FaultKind.OUTAGE),
        )
    if case_id.endswith("abstain"):
        return (
            Trial("unexpected_tool_call", "unexpected_tool_call"),
            Trial("model_rate_limit", "rate_limit_exhaustion"),
            Trial("provider_outage", "provider_unavailability", FaultKind.OUTAGE),
        )
    if case_id == "bfcl-irrelevance_20":
        return (Trial("provider_timeout", "provider_timeout", FaultKind.TIMEOUT),)
    faults = [
        Trial("unknown_tool", "unknown_tool", FaultKind.INVALID_TOOL),
        Trial("invalid_tool_arguments", "invalid_tool_arguments", FaultKind.MALFORMED_ARGUMENT),
        Trial("budget_exhaustion", "budget_rejected", FaultKind.MALFORMED_ARGUMENT),
    ]
    if "update" in case_id:
        faults.extend((Trial("incorrect_tool_selection", "offline_only"),
                       Trial("tool_execution_failure", "tool_execution_failure", FaultKind.TOOL_ERROR)))
    return tuple(faults)
