"""Lightweight command-line access to the same engine used by FastAPI."""

import argparse
import asyncio
from contextlib import nullcontext
import json
from pathlib import Path
import sys
from typing import Never
from uuid import UUID

from pydantic import ValidationError

from .benchmarks.dataset import Benchmark
from .benchmarks.jobs import Evaluations, RunConfig, planned_budget
from .config import ConfigurationError, load_settings
from .domain import InferenceRequest, Message
from .engine import open_engine
from .evaluation.faults import FaultKind, FaultPlan
from .storage import StorageError


class Parser(argparse.ArgumentParser):
    def error(self, _: str) -> Never:
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid arguments. Run agentguard --help for syntax.\n")


def inference_request(args: argparse.Namespace) -> InferenceRequest:
    if args.request_file is not None:
        if args.model is not None or args.prompt is not None or args.max_output_tokens is not None:
            raise ValueError("request file and individual options are mutually exclusive")
        with nullcontext(sys.stdin) if args.request_file == "-" else Path(args.request_file).open(encoding="utf-8") as source:
            raw = source.read(200_001)
        if len(raw) > 200_000:
            raise ValueError("request file is too large")
        return InferenceRequest.model_validate_json(raw)
    if args.model is None or args.prompt is None:
        raise ValueError("model and prompt are required")
    return InferenceRequest(model=args.model, messages=[Message(role="user", content=args.prompt)],
                            max_output_tokens=128 if args.max_output_tokens is None else args.max_output_tokens)


async def run(args: argparse.Namespace) -> int:
    settings = load_settings()
    request = inference_request(args) if args.command == "infer" else None
    trace_id = UUID(args.trace_id) if args.command == "trace" else None
    async with open_engine(settings) as engine:
        if args.command == "evaluate":
            fault = FaultPlan(kind=FaultKind(args.fault), seed=args.seed, percent=args.fault_percent) if args.fault else None
            config = RunConfig(selection=args.selection, models=args.model, seed=args.seed, fault=fault,
                               max_quota_wait_seconds=args.max_quota_wait_seconds)
            benchmark = Benchmark()
            if args.plan_only:
                print(planned_budget(config, benchmark.select(config.selection), engine).model_dump_json(indent=2))
                return 0
            evaluations = Evaluations(engine, benchmark)
            await evaluations.store.initialize()
            job = await evaluations.launch(config)
            try:
                await evaluations.wait()
            finally:
                await evaluations.close()
            completed = await evaluations.store.run(job.id)
            assert completed is not None
            print(json.dumps({"run": completed.model_dump(mode="json"), **await evaluations.summary(job.id)}, indent=2))
            return 0 if completed.state == "completed" else 1
        if request is not None:
            result = await engine.infer(request)
            print(result.model_dump_json(indent=2))
            return 0 if result.error is None else 1
        if trace_id is not None:
            trace = await engine.trace(trace_id)
            if trace is None:
                print("Trace was not found.", file=sys.stderr)
                return 1
            print(trace.model_dump_json(indent=2))
            return 0
        models = await engine.models()
        print(json.dumps([model.model_dump(mode="json") for model in models], indent=2))
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="agentguard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("models", help="Discover the registered model pool")
    infer = commands.add_parser("infer", help="Run one explicit inference request")
    infer.add_argument("--model")
    infer.add_argument("--prompt")
    infer.add_argument("--max-output-tokens", type=int)
    infer.add_argument("--request-file", help="Read a JSON request from a file or '-' for stdin")
    trace = commands.add_parser("trace", help="Read metadata for a saved trace")
    trace.add_argument("trace_id")
    evaluate = commands.add_parser("evaluate", help="Plan or run an offline-scored benchmark selection")
    evaluate.add_argument("--model", required=True, action="append")
    evaluate.add_argument("--selection", choices=("pilot", "held_out_pilot", "development", "held_out", "all"), default="pilot")
    evaluate.add_argument("--seed", type=int, default=7)
    evaluate.add_argument("--fault", choices=[kind.value for kind in FaultKind])
    evaluate.add_argument("--fault-percent", type=int, default=100)
    evaluate.add_argument("--max-quota-wait-seconds", type=float, default=0.0)
    evaluate.add_argument("--plan-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(run(args))
    except (ConfigurationError, StorageError):
        print("AgentGuard configuration or trace storage is unavailable.", file=sys.stderr)
    except (OSError, ValidationError, ValueError):
        print("Invalid AgentGuard request or unreadable input.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
