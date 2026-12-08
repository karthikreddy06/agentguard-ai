"""FastAPI entry point for the local AgentGuard core."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal, cast

import asyncio
import re

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .analytics import Analytics, router as analytics_router
from .benchmarks.api import router as evaluation_router
from .benchmarks.dataset import Benchmark
from .benchmarks.jobs import Evaluations
from .config import Settings, load_settings
from .dashboard import router as dashboard_router
from .domain import Contract, ErrorKind, Failure, InferenceRequest, InferenceResult
from .engine import Engine, open_engine
from .registry import ModelStatus
from .routing.api import History, router as routing_router
from .storage import StorageError

MAX_REQUEST_BYTES = 256 * 1024


class RequestProtection:
    """Bound JSON buffering and optionally reject non-loopback Host headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = headers.get("host", "").lower()
        settings = scope["app"].state.engine.settings
        if settings.loopback_hosts_only and not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", host):
            await self.reject(scope, receive, send, 400, "invalid_host", "Use the configured loopback host.")
            return
        if scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        length = headers.get("content-length")
        if length is not None and (not length.isascii() or not length.isdecimal()):
            await self.reject(scope, receive, send, 400, "invalid_length", "Invalid request length.")
            return
        if length is not None:
            digits = length.lstrip("0") or "0"
            if len(digits) > 6 or int(digits) > MAX_REQUEST_BYTES:
                await self.reject(scope, receive, send, 413, "request_too_large", "Request exceeds the body limit.")
                return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_REQUEST_BYTES:
                await self.reject(scope, receive, send, 413, "request_too_large", "Request exceeds the body limit.")
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        delivered = False

        async def read_once() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, read_once, send)

    @staticmethod
    async def reject(scope: Scope, receive: Receive, send: Send, status: int, code: str, detail: str) -> None:
        failure = Failure(kind=ErrorKind.REQUEST, code=code, message=detail)
        response = JSONResponse({"error": failure.model_dump(mode="json")}, status_code=status)
        await response(scope, receive, send)


class Health(Contract):
    status: Literal["ok", "degraded"]
    sqlite_ready: bool
    groq_enabled: bool


def status_for(error: Failure) -> int:
    if error.code in {"unknown_model", "model_unavailable"}:
        return 404
    if error.code == "request_too_large":
        return 413
    if error.kind in {ErrorKind.REQUEST, ErrorKind.MODEL_VALIDATION}:
        return 422
    if error.code in {"rate_limited", "provider_cooldown", "request_budget_exhausted", "token_budget_exhausted", "concurrency_limit"}:
        return 429
    if error.code in {"provider_disabled", "billing_restricted"} or error.kind == ErrorKind.STORAGE:
        return 503
    if error.code == "timeout":
        return 504
    return 502


def create_app(settings: Settings | None = None, *, groq_transport: httpx.AsyncBaseTransport | None = None,
               ollama_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_engine(settings or load_settings(), groq_transport=groq_transport,
                               ollama_transport=ollama_transport) as engine:
            app.state.engine = engine
            evaluations = Evaluations(engine, Benchmark())
            await evaluations.store.initialize()
            app.state.evaluations = evaluations
            history = History(engine.store)
            await history.initialize()
            app.state.routing_history = history
            analytics = Analytics(engine.store)
            await asyncio.to_thread(analytics.initialize)
            app.state.analytics = analytics
            try:
                yield
            finally:
                await evaluations.close()

    app = FastAPI(title="AgentGuard AI", version="1.0.0", lifespan=lifespan)
    app.add_middleware(RequestProtection)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (5173, 4173)],
        allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
    )
    app.include_router(evaluation_router)
    app.include_router(routing_router)
    app.include_router(analytics_router)
    app.include_router(dashboard_router)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
        failure = Failure(kind=ErrorKind.REQUEST, code="invalid_request", message="Request body does not match the inference schema.")
        return JSONResponse({"error": failure.model_dump(mode="json")}, status_code=422)

    @app.exception_handler(StorageError)
    async def storage_unavailable(_: Request, __: StorageError) -> JSONResponse:
        failure = Failure(kind=ErrorKind.STORAGE, code="storage_unavailable", message="Execution trace storage is unavailable.")
        return JSONResponse({"error": failure.model_dump(mode="json")}, status_code=503)

    @app.get("/health", response_model=Health)
    async def health(request: Request) -> JSONResponse:
        engine = cast(Engine, request.app.state.engine)
        ready = await engine.store.ready()
        body = Health(status="ok" if ready else "degraded", sqlite_ready=ready,
                      groq_enabled=engine.settings.groq_enabled)
        return JSONResponse(body.model_dump(mode="json"), status_code=200 if ready else 503)

    @app.get("/v1/models", response_model=list[ModelStatus])
    async def models(request: Request) -> list[ModelStatus]:
        engine = cast(Engine, request.app.state.engine)
        return await engine.models()

    @app.post("/v1/infer", response_model=InferenceResult)
    async def infer(body: InferenceRequest, request: Request) -> JSONResponse:
        engine = cast(Engine, request.app.state.engine)
        result = await engine.infer(body)
        return JSONResponse(result.model_dump(mode="json"), status_code=status_for(result.error) if result.error else 200)

    return app


app = create_app()
