"""Verified, packaged benchmark inputs and separate offline references."""

from hashlib import sha256
from functools import cached_property
from importlib.resources import files
import json
from typing import Literal

from pydantic import Field, JsonValue

from ..domain import Contract
from ..evaluation.runtime import RuntimeTask
from ..evaluation.simulator import State

BENCHMARK_ID = "agentguard-foundation-v1"
Split = Literal["development", "held_out"]
Selection = Literal["pilot", "held_out_pilot", "development", "held_out", "all"]
Origin = Literal["bfcl", "original"]
PILOT = ("bfcl-simple_python_1", "bfcl-multiple_1", "bfcl-irrelevance_0",
         "orders-extract", "inventory-update-a", "appointments-read-write")
HELD_OUT_PILOT = ("bfcl-simple_python_382", "bfcl-multiple_22", "bfcl-irrelevance_226",
                  "support-extract", "shipments-update-a", "support-read-write")


class Case(RuntimeTask):
    origin: Origin
    family: str
    split: Split


class ReferenceStep(Contract):
    criterion: Literal["tool", "abstain", "json"]
    tool: str | None = None
    alternatives: dict[str, list[JsonValue]] | None = None
    structured: dict[str, JsonValue] | None = None


class Reference(Contract):
    id: str
    steps: list[ReferenceStep] = Field(min_length=1, max_length=2)
    final_state: State | None = None


class DatasetError(Exception):
    """The packaged benchmark is missing or inconsistent."""


class Benchmark:
    def __init__(self) -> None:
        resource = files(__package__).joinpath("data")
        try:
            self.manifest = json.loads(resource.joinpath("manifest.json").read_text(encoding="utf-8"))
            inputs = resource.joinpath("cases.jsonl").read_bytes()
            if sha256(inputs).hexdigest() != self.manifest["derived_files"]["cases.jsonl"]:
                raise ValueError("dataset checksum")
            self.cases = tuple(Case.model_validate_json(row) for row in inputs.splitlines())
            if len(self.cases) != len({case.id for case in self.cases}):
                raise ValueError("duplicate case")
            family_splits: dict[tuple[Origin, str], Split] = {}
            for case in self.cases:
                family = (case.origin, case.family)
                if family_splits.setdefault(family, case.split) != case.split:
                    raise ValueError("family split leakage")
        except (OSError, KeyError, ValueError):
            raise DatasetError("Benchmark data failed integrity checks.") from None

    def select(self, selection: Selection) -> tuple[Case, ...]:
        if selection in {"pilot", "held_out_pilot"}:
            indexed = {case.id: case for case in self.cases}
            return tuple(indexed[case_id] for case_id in (PILOT if selection == "pilot" else HELD_OUT_PILOT))
        return tuple(case for case in self.cases if selection == "all" or case.split == selection)

    def reference(self, case_id: str) -> Reference:
        return self._references[case_id]

    def verify_references(self) -> None:
        """Load private labels only when an offline evaluation starts."""
        if len(self._references) != len(self.cases):
            raise DatasetError("Benchmark references do not match the case manifest.")

    @cached_property
    def _references(self) -> dict[str, Reference]:
        try:
            labels = files(__package__).joinpath("data", "references.jsonl").read_bytes()
            if sha256(labels).hexdigest() != self.manifest["derived_files"]["references.jsonl"]:
                raise ValueError("reference checksum")
            references = [Reference.model_validate_json(row) for row in labels.splitlines()]
            indexed = {row.id: row for row in references}
            if len(self.cases) != len(references) or len(references) != len(indexed):
                raise ValueError("reference cardinality")
            if any(len(case.steps) != len(indexed[case.id].steps) for case in self.cases):
                raise ValueError("case/reference lengths")
            return indexed
        except (OSError, KeyError, ValueError):
            raise DatasetError("Benchmark references failed integrity checks.") from None
