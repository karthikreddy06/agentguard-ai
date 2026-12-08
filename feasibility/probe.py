"""Run the small AgentGuard model feasibility suite, emitting one JSON record per call."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from dotenv import dotenv_values
import httpx


LOCAL = "llama3.2:1b"
CLOUD = ("openai/gpt-oss-20b", "qwen/qwen3.8-27b", "openai/gpt-oss-120b")
LOCAL_URL = "http://127.0.0.1:11434/api/chat"
CLOUD_URL = "https://api.groq.com/openai/v1/chat/completions"


def object_schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def tool(name, description, properties):
    return {"type": "function", "function": {"name": name, "description": description,
                                               "parameters": object_schema(properties)}}


SHIPMENT = tool("track_shipment", "Look up the delivery status of an existing shipment.",
                {"shipment_id": {"type": "string"}})
INVENTORY = tool("lookup_stock", "Look up stock for an item before it is ordered.",
                 {"sku": {"type": "string"}})
ROOMS = tool("find_rooms", "Search room availability by ISO date, duration in minutes, and screen requirement.",
             {"date": {"type": "string"}, "duration_minutes": {"type": "integer"},
              "needs_screen": {"type": "boolean"}})
TICKET_SCHEMA = object_schema({"ticket_id": {"type": "string"},
                               "copies": {"type": "integer"}, "urgent": {"type": "boolean"}})
TICKET_OBJECT = {"ticket_id": "QA-42", "copies": 3, "urgent": False}
TICKET_PROMPT = ("Turn this note into a JSON object: ticket QA-42 requests three copies and is not urgent. "
                 "Use exactly the keys ticket_id, copies, and urgent. Use a string, integer, and boolean "
                 "respectively. Output only the raw JSON object, with no Markdown.")
CASES = (
    {"id": "deduction", "category": "basic reasoning", "kind": "text", "expected": "Mina",
     "prompt": "Mina finished before Jon. Rui finished after Jon. Who finished first? Reply with just the name."},
    {"id": "state_update", "category": "basic reasoning", "kind": "text", "expected": "green",
     "prompt": ("A blue token is in box A and a green token is in box B. Swap the boxes' contents, then "
                "move the token from box B to empty box C. What color is left in box A? Reply with only the color.")},
    {"id": "discount_then_tax", "category": "mathematical reasoning", "kind": "text", "expected": "94.50",
     "prompt": ("Buy three items at 35.00 each. Apply a 20% discount to their combined price, add a 6.00 shipping "
                "fee, then apply 5% tax to the entire resulting subtotal. Reply with only the final amount, "
                "using exactly two decimal places and no currency symbol.")},
    {"id": "json_prompt", "category": "structured JSON", "kind": "json", "expected": TICKET_OBJECT,
     "prompt": TICKET_PROMPT},
    {"id": "instruction_format", "category": "instruction following", "kind": "text",
     "expected": "PEAR/PLUM/FIG",
     "prompt": ("Reverse the order of these words: fig, plum, pear. Convert to uppercase and join with a single "
                "slash, with no spaces and no other characters. Reply with only that string.")},
    {"id": "tool_selection", "category": "function calling", "kind": "call", "tools": [INVENTORY, SHIPMENT],
     "expected": {"name": "track_shipment", "arguments": {"shipment_id": "AG-204"}},
     "prompt": "I already placed the order. Find the delivery status for shipment AG-204 using the appropriate tool."},
    {"id": "tool_arguments", "category": "tool argument correctness", "kind": "call", "tools": [ROOMS],
     "expected": {"name": "find_rooms", "arguments": {"date": "2028-02-29", "duration_minutes": 90,
                                                       "needs_screen": False}},
     "prompt": ("Use the room availability tool to find a room for 29 February 2028 for one and a half hours. "
                "No screen is needed. Search only, do not book anything.")},
    {"id": "tool_abstention", "category": "function calling", "kind": "abstain", "tools": [INVENTORY, SHIPMENT],
     "expected": "READY",
     "prompt": "Do not use a tool. Just reply with the exact uppercase word READY, with no other text."},
    {"id": "json_native", "category": "structured JSON", "kind": "json", "expected": TICKET_OBJECT,
     "prompt": TICKET_PROMPT, "schema": TICKET_SCHEMA},
)


def payload_for(model, case):
    payload = {"model": model, "messages": [{"role": "user", "content": case["prompt"]}], "stream": False}
    if model == LOCAL:
        payload["options"] = {"temperature": 0, "num_predict": 192, "num_ctx": 4096, "seed": 7}
        payload["keep_alive"] = "5m"
        if "schema" in case:
            payload["format"] = case["schema"]
    else:
        payload.update(temperature=0, max_completion_tokens=512, reasoning_effort="low", seed=7)
        if "schema" in case:
            payload["response_format"] = {"type": "json_schema",
                                          "json_schema": {"name": "ticket", "strict": True,
                                                          "schema": case["schema"]}}
    if "tools" in case:
        payload["tools"] = case["tools"]
        if model != LOCAL:
            payload["tool_choice"] = "auto"
    return payload


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def same_json(actual, expected):
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def check(case, message):
    content = message.get("content") or ""
    calls = message.get("tool_calls") or []
    expected = case["expected"]
    if case["kind"] == "call":
        if len(calls) != 1:
            return "missing_native_call" if not calls else "unexpected_call_count"
        function = calls[0].get("function") or {}
        if function.get("name") != expected["name"]:
            return "wrong_function"
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments, object_pairs_hook=unique_object)
            except ValueError:
                return "invalid_tool_argument_json"
        return "pass" if same_json(arguments, expected["arguments"]) else "wrong_tool_arguments"
    if calls:
        return "unexpected_tool_call"
    if case["kind"] == "json":
        try:
            actual = json.loads(content, object_pairs_hook=unique_object)
        except ValueError:
            return "invalid_json"
        return "pass" if same_json(actual, expected) else "wrong_json_fields_types_or_values"
    actual = content.strip()
    if case["category"] == "basic reasoning":
        return "pass" if actual.casefold() == expected.casefold() else "wrong_text"
    return "pass" if actual == expected else "wrong_text"


def make_request(client, model, case, key):
    local = model == LOCAL
    payload = payload_for(model, case)
    record = {"started_at": datetime.now(timezone.utc).isoformat(), "model": model,
              "case": case["id"], "category": case["category"], "request": payload,
              "expected": case["expected"]}
    headers = {} if local else {"Authorization": f"Bearer {key}"}
    start = time.perf_counter()
    try:
        response = client.post(LOCAL_URL if local else CLOUD_URL, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        record.update(elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
                      result="transport_error", error={"type": type(exc).__name__, "message": str(exc)})
        return record
    record.update(elapsed_ms=round((time.perf_counter() - start) * 1000, 2), http_status=response.status_code,
                  rate_headers={name: value for name, value in response.headers.items()
                                if name.startswith(("x-ratelimit-", "x-rate-limit-")) or name == "retry-after"})
    try:
        data = response.json()
    except ValueError:
        record.update(result="non_json_api_response", error=response.text[:300])
        return record
    if not response.is_success:
        record.update(result="api_error", error=data.get("error"))
        return record
    if local:
        message = data.get("message", {})
        record.update(usage={"prompt_tokens": data.get("prompt_eval_count"),
                             "completion_tokens": data.get("eval_count")},
                      timing_ns={name: data.get(name) for name in ("total_duration", "load_duration",
                                                                   "prompt_eval_duration", "eval_duration")},
                      finish_reason=data.get("done_reason"))
    else:
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message", {})
        record.update(usage=data.get("usage"), finish_reason=choice.get("finish_reason"),
                      returned_model=data.get("model"), system_fingerprint=data.get("system_fingerprint"))
    record["response"] = {name: message[name] for name in ("content", "tool_calls") if name in message}
    record["result"] = check(case, message)
    return record


def cloud_restricted(record):
    if record.get("http_status") in (401, 402, 403, 429):
        return True
    if record.get("result") not in ("api_error", "non_json_api_response"):
        return False
    error = record.get("error")
    if isinstance(error, dict) and error.get("code") == "blocked_api_access":
        return True
    error_text = str(error).casefold()
    return any(term in error_text for term in ("billing", "payment required", "spend limit", "upgrade your plan"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("local", "cloud"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    key = None
    models = (LOCAL,)
    if args.provider == "cloud":
        key = dotenv_values(Path(__file__).resolve().parents[1] / ".env", interpolate=False).get("GROQ_API_KEY")
        if not key:
            parser.error("GROQ_API_KEY is missing from the workspace .env")
        models = CLOUD
    with args.output.open("x", encoding="utf-8") as output, httpx.Client(timeout=90, trust_env=False) as client:
        previous_start = None
        for case in CASES:
            for model in models:
                if key and previous_start is not None:
                    time.sleep(max(0, 3.1 - (time.monotonic() - previous_start)))
                previous_start = time.monotonic()
                record = make_request(client, model, case, key)
                line = json.dumps(record, ensure_ascii=False)
                if key:
                    line = line.replace(key, "[REDACTED]")
                print(line, file=output, flush=True)
                print(model, case["id"], record["result"], record["elapsed_ms"], flush=True)
                if key and cloud_restricted(record):
                    return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
