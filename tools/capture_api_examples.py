"""Capture safe response excerpts for the local Docker release API."""

import json
from pathlib import Path
from time import monotonic, sleep

import httpx

BASE = "http://127.0.0.1:18000"
INFERENCE = {"model": "llama3.2:1b", "messages": [{"role": "user", "content": "Reply with READY."}],
             "max_output_tokens": 32}
EVALUATION = {"selection": "pilot", "models": ["llama3.2:1b"], "seed": 7,
              "fault": {"kind": "provider_timeout", "seed": 7}}
BODIES = {
    "/v1/infer": INFERENCE,
    "/v1/infer/adaptive": {"request": INFERENCE, "policy": "always-local", "budget": {"attempts": 1, "wall_ms": 15000}},
    "/v1/evaluations/plan": EVALUATION,
    "/v1/evaluations": EVALUATION,
    "/v1/dashboard/playground": {"mode": "manual", "request": INFERENCE},
    "/v1/dashboard/sandbox": {"family": "orders", "format": "workflow", "fault": "missing_argument"},
}


def excerpt(value):
    if isinstance(value, list):
        return [excerpt(item) for item in value[:2]]
    if isinstance(value, dict):
        return {key: excerpt(item) for key, item in value.items()}
    return value


def capture() -> dict:
    with httpx.Client(base_url=BASE, timeout=25) as client:
        spec = client.get("/openapi.json").raise_for_status().json()
        posted = {path: client.post(path, json=body).raise_for_status() for path, body in BODIES.items()}
        ids = {
            "run_id": posted["/v1/evaluations"].json()["id"],
            "routing_id": posted["/v1/infer/adaptive"].json()["id"],
            "trace_id": posted["/v1/infer"].json()["trace_id"],
        }
        deadline = monotonic() + 8
        while monotonic() < deadline:
            if client.get(f"/v1/evaluations/{ids['run_id']}").raise_for_status().json()["state"] == "completed":
                break
            sleep(.15)
        else:
            raise RuntimeError("The synthetic evaluation did not complete.")
        experiment = client.get("/v1/analytics/experiments?limit=1").raise_for_status().json()["items"][0]["id"]
        examples = []
        for template, methods in spec["paths"].items():
            for method in methods:
                params = (ids | {"run_id": experiment}) if template.startswith("/v1/analytics/experiments/") else ids
                path = template.format(**params)
                request = {"method": method.upper(), "path": path}
                if method == "post":
                    request["json"] = BODIES[template]
                    response = posted[template]
                else:
                    response = client.get(path).raise_for_status()
                examples.append({"operation": f"{method.upper()} {template}", "request": request,
                                 "response": {"status": response.status_code, "json": excerpt(response.json())}})
    return {"api_version": spec["info"]["version"], "base_url": BASE,
            "source": "Verified local Docker requests. Array excerpts show at most their first two items.",
            "operations": examples}


if __name__ == "__main__":
    examples = capture()
    output = Path("docs/api-examples.json")
    output.write_text(json.dumps(examples, indent=2, ensure_ascii=False) + "\n")
    print(f"Captured {len(examples['operations'])} operations in {output}.")
