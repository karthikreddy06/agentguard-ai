"""Reproduce the pinned derived data from an already downloaded upstream directory."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from agentguard.benchmarks.dataset import Case, Reference, ReferenceStep
from agentguard.evaluation.runtime import Step
from agentguard.domain import Schema, Tool
from agentguard.evaluation.simulator import WORKFLOWS, State, object_schema, workflow_tools
from agentguard.evaluation.validators import RuntimePolicy

REVISION = "58f57e9124ea981403792dd51e00a6577e621fae"
BASE = f"https://raw.githubusercontent.com/ShishirPatil/gorilla/{REVISION}/"
MODULE = "berkeley-function-call-leaderboard/bfcl_eval/"
DATA = MODULE + "data/"
CASES = {
    "simple_python": {
        1: "mathematics", 4: "mathematics", 11: "mathematics", 19: "mathematics",
        27: "physics", 138: "finance", 153: "finance", 216: "text_analysis",
        266: "arts_history", 281: "arts_history", 321: "sports", 382: "travel",
    },
    "multiple": {
        1: "mathematics", 12: "finance", 28: "mathematics", 31: "mathematics",
        41: "physics", 60: "weather",
        18: "arts_history", 19: "arts_history", 22: "sports", 94: "travel",
    },
    "irrelevance": {
        0: "mathematics", 13: "mathematics", 28: "mathematics", 70: "finance",
        15: "arts_history", 20: "travel", 163: "arts_history", 226: "travel",
    },
}
HELD_FAMILIES = {"arts_history", "sports", "travel"}
SOURCE_FILES = {
    "LICENSE": "LICENSE", "data_readme.md": DATA + "README.md",
    "checker.py": MODULE + "eval_checker/ast_eval/ast_checker.py",
    "runner.py": MODULE + "eval_checker/eval_runner.py",
}
for group in CASES:
    SOURCE_FILES[f"{group}.json"] = DATA + f"BFCL_v4_{group}.json"
    if group != "irrelevance":
        SOURCE_FILES[f"{group}_answers.json"] = DATA + f"possible_answer/BFCL_v4_{group}.json"


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def upstream_rows(root: Path, filename: str) -> dict[str, bytes]:
    return {json.loads(line)["id"]: line for line in (root / filename).read_bytes().splitlines()}


def tool_name(value: str) -> str:
    return value.replace(".", "_")


def original_fixtures() -> tuple[list[Case], list[Reference]]:
    examples: dict[str, tuple[JsonValue, JsonValue, JsonValue]] = {
        "orders": ("open", "confirmed", "cancelled"),
        "inventory": (10, 18, 0),
        "appointments": ("09:00", "10:00", "11:00"),
        "support": ("normal", "high", "low"),
        "shipments": ("pending", "in_transit", "delivered"),
    }
    cases, answers = [], []
    for family, flow in WORKFLOWS.items():
        initial, first, second = examples[family]
        split = "held_out" if family in {"support", "shipments"} else "development"
        tools = workflow_tools(family)
        policy = RuntimePolicy(tool_mode="required", max_tool_calls=1)
        prefix = family[:3].upper()
        for index, kind in enumerate(("update-a", "update-b", "read", "extract", "abstain", "read-write"), 1):
            target, other = f"{prefix}-{index}A", f"{prefix}-{index}B"
            state: State = {target: initial, other: "12:00" if family == "appointments" else initial}
            expected = dict(state)
            identifiers = {flow.id_field: [target]}
            read_step = Step(prompt=f"Use exactly one registered tool to look up {flow.id_field} {target}. Do not change any record.",
                             tools=tools, policy=policy)
            read_ref = ReferenceStep(criterion="tool", tool=flow.read, alternatives=identifiers)
            if kind == "read":
                steps, reference = [read_step], [read_ref]
            elif kind == "abstain":
                abstention = Step(prompt=f"Leave {target} unchanged without calling tools. Reply with exactly {prefix}-READY.",
                                  tools=tools, policy=RuntimePolicy(tool_mode="forbidden", required_text=f"{prefix}-READY"))
                steps, reference = [abstention], [ReferenceStep(criterion="abstain")]
            elif kind == "extract":
                schema = object_schema({flow.id_field: Schema(type="string"), flow.field: Schema(type=flow.kind)})
                steps = [Step(prompt=f"Extract the record into the supplied JSON schema. The record ID is {target}; its {flow.field} is {first}.",
                              output_schema=schema)]
                reference = [ReferenceStep(criterion="json", structured={flow.id_field: target, flow.field: first})]
            else:
                value = second if kind == "update-b" else first
                update = Step(prompt=f"Use exactly one registered tool to set {flow.field} to {value} for {flow.id_field} {target}. "
                                     f"Leave all other records unchanged, including {other}.", tools=tools, policy=policy)
                update_ref = ReferenceStep(criterion="tool", tool=flow.write, alternatives=identifiers | {flow.field: [value]})
                steps, reference = ([read_step, update], [read_ref, update_ref]) if kind == "read-write" else ([update], [update_ref])
                expected[target] = value
            case_id = f"{family}-{kind}"
            cases.append(Case(id=case_id, origin="original", family=family, split=split, simulator=family,
                              initial_state=state, steps=steps))
            answers.append(Reference(id=case_id, steps=reference, final_state=expected))
    return cases, answers


def write_dataset(root: Path, output: Path) -> None:
    cases, answers, provenance = [], [], {}
    for group, items in CASES.items():
        inputs = upstream_rows(root, f"{group}.json")
        keys = upstream_rows(root, f"{group}_answers.json") if group != "irrelevance" else {}
        for number, family in items.items():
            upstream_id = f"{group}_{number}"
            record = json.loads(inputs[upstream_id])
            case_id = f"bfcl-{upstream_id}"
            tools = []
            for raw in record["function"]:
                parameters = raw["parameters"]
                if set(parameters["required"]) != set(parameters["properties"]):
                    raise ValueError(f"Optional parameter in selected record {upstream_id}")
                properties = {name: Schema(type=cast(str, "number" if field["type"] == "float" else field["type"]))
                              for name, field in parameters["properties"].items()}
                tools.append(Tool(name=tool_name(raw["name"]), description=raw["description"],
                                  parameters=object_schema(properties)))
            if len({tool.name for tool in tools}) != len(tools):
                raise ValueError("Tool aliases collide.")
            prompt, = record["question"][0]
            if len(record["question"]) != 1 or prompt["role"] != "user":
                raise ValueError("Expected a single user utterance.")
            cases.append(Case(id=case_id, origin="bfcl", family=family,
                              split="held_out" if family in HELD_FAMILIES else "development",
                              steps=[Step(prompt=prompt["content"], tools=tools)]))
            provenance[case_id] = {"source_id": upstream_id, "category": group, "input_line_sha256": digest(inputs[upstream_id])}
            if keys:
                [expected] = json.loads(keys[upstream_id])["ground_truth"]
                [(name, alternatives)] = list(expected.items())
                selected = next(tool for tool in tools if tool.name == tool_name(name))
                assert set(alternatives) == set(selected.parameters.required or [])
                for field, values in alternatives.items():
                    assert values and selected.parameters.properties is not None
                    assert all(selected.parameters.properties[field].accepts(value) for value in values)
                answers.append(Reference(id=case_id, steps=[ReferenceStep(criterion="tool", tool=tool_name(name), alternatives=alternatives)]))
                provenance[case_id]["reference_line_sha256"] = digest(keys[upstream_id])
            else:
                answers.append(Reference(id=case_id, steps=[ReferenceStep(criterion="abstain")]))
    originals, original_answers = original_fixtures()
    cases.extend(originals)
    answers.extend(original_answers)
    output.mkdir(parents=True, exist_ok=True)
    derived = {}
    for filename, rows in (("cases.jsonl", cases), ("references.jsonl", answers)):
        data = "".join(row.model_dump_json(exclude_none=True) + "\n" for row in rows).encode()
        (output / filename).write_bytes(data)
        derived[filename] = digest(data)
    (output / "BFCL-LICENSE.txt").write_bytes((root / "LICENSE").read_bytes())
    (output / "manifest.json").write_text(json.dumps({
        "id": "agentguard-foundation-v1", "revision": REVISION,
        "bfcl_license": "Apache-2.0",
        "upstream_files": {name: {"url": BASE + path, "sha256": digest((root / name).read_bytes())}
                           for name, path in SOURCE_FILES.items()},
        "derived_files": derived, "bfcl_cases": provenance,
        "scoring": "BFCL V4 adapted native-call scalar subset; original exact typed arguments and full simulator state",
        "original_cases": [case.id for case in originals],
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_dataset(args.sources, args.output)
