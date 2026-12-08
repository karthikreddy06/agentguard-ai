"""ASGI routes for benchmark metadata and bounded evaluation jobs."""

from typing import cast
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import JsonValue

from .dataset import BENCHMARK_ID
from .jobs import Evaluations, JobBusy, Run, RunConfig, planned_budget
from .scoring import failure_statistics

router = APIRouter(prefix="/v1")


def service(request: Request) -> Evaluations:
    return cast(Evaluations, request.app.state.evaluations)


async def require_run(evaluations: Evaluations, run_id: UUID) -> Run:
    run = await evaluations.store.run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Evaluation run was not found.")
    return run


@router.get("/benchmarks")
async def discover(request: Request) -> dict[str, JsonValue]:
    benchmark = service(request).benchmark
    return {"benchmarks": [{"id": BENCHMARK_ID, "cases": len(benchmark.cases),
                            "splits": {part: len(benchmark.select(part)) for part in ("development", "held_out", "pilot", "held_out_pilot")},
                            "bfcl_revision": benchmark.manifest["revision"],
                            "scoring": benchmark.manifest["scoring"]}]}


@router.post("/evaluations/plan")
async def plan(body: RunConfig, request: Request) -> dict[str, JsonValue]:
    evaluations = service(request)
    return planned_budget(body, evaluations.benchmark.select(body.selection), evaluations.engine).model_dump(mode="json")


@router.post("/evaluations", status_code=202)
async def create(body: RunConfig, request: Request) -> Run:
    try:
        return await service(request).launch(body)
    except JobBusy:
        raise HTTPException(status_code=429, detail="One evaluation run is already active.") from None


@router.get("/evaluations/{run_id}")
async def status(run_id: UUID, request: Request) -> Run:
    return await require_run(service(request), run_id)


@router.get("/evaluations/{run_id}/results")
async def results(run_id: UUID, request: Request) -> dict[str, JsonValue]:
    evaluations = service(request)
    await require_run(evaluations, run_id)
    return await evaluations.summary(run_id)


@router.get("/evaluations/{run_id}/failures")
async def failures(run_id: UUID, request: Request) -> dict[str, dict[str, dict[str, int]]]:
    evaluations = service(request)
    await require_run(evaluations, run_id)
    return failure_statistics(await evaluations.store.results(run_id))
