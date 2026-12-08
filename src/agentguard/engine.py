"""Explicit model dispatch, validation, quotas, and tracing for the API and CLI."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timezone
import re
import time
from uuid import UUID, uuid4

import httpx

from .config import Settings
from .domain import Completion, Cost, ErrorKind, Failure, InferenceRequest, InferenceResult, ProviderName, Trace
from .evaluation.failures import ValidationProblem
from .evaluation.validators import inspect
from .providers.base import Provider, ProviderReply
from .providers.groq import GROQ_ORIGIN, GroqProvider
from .providers.ollama import OllamaProvider
from .registry import POOL, ModelSpec, ModelStatus
from .storage import SQLiteStore


GROQ_CREDENTIAL = re.compile(r"\bgsk_[A-Za-z0-9_-]{12,}")


def quota_pause(reply: ProviderReply) -> float:
    if reply.error and reply.error.code == "billing_restricted":
        return 86_400
    quota = reply.quota
    pauses = [0.0]
    if quota is not None:
        if quota.remaining_requests == 0:
            pauses.append(quota.request_reset_seconds or 60)
        if quota.remaining_tokens == 0:
            pauses.append(quota.token_reset_seconds or 60)
    if reply.error and reply.error.code == "rate_limited":
        retry_after = quota.retry_after_seconds if quota is not None else None
        pauses.append(max(1.0, retry_after) if retry_after is not None else 60)
    return max(pauses)


class Engine:
    def __init__(self, settings: Settings, store: SQLiteStore, providers: Mapping[ProviderName, Provider]) -> None:
        self.settings = settings
        self.store = store
        self.providers = providers
        self.slots = {
            ProviderName.OLLAMA: asyncio.Semaphore(settings.ollama_concurrency),
            ProviderName.GROQ: asyncio.Semaphore(settings.groq_concurrency),
        }

    async def models(self) -> list[ModelStatus]:
        async def discover(name: ProviderName, provider: Provider) -> tuple[ProviderName, set[str] | None]:
            return name, await provider.discover()

        catalogs = dict(await asyncio.gather(*(discover(name, provider) for name, provider in self.providers.items())))
        result = []
        for spec in POOL.values():
            model = spec.model
            catalog = catalogs.get(model.provider)
            if model.provider not in self.providers:
                result.append(ModelStatus(model=model, availability="disabled"))
            elif catalog is None:
                result.append(ModelStatus(model=model, availability="unknown"))
            else:
                result.append(ModelStatus(model=model, availability="available" if model.id in catalog else "unavailable"))
        return result

    def has_credential(self, value: str) -> bool:
        secret = self.settings.groq_api_key
        configured = secret.get_secret_value() if secret is not None else ""
        return bool((configured and configured in value) or GROQ_CREDENTIAL.search(value))

    def validate_completion(self, request: InferenceRequest, response: Completion) -> Completion:
        response = inspect(response, request.tools, request.json_schema)
        if self.has_credential(response.model_dump_json()):
            raise ValueError("credential in model output")
        return response

    def preflight(self, request: InferenceRequest, spec: ModelSpec | None, request_bytes: int) -> Failure | None:
        if request_bytes == 0:
            return Failure(kind=ErrorKind.REQUEST, code="invalid_encoding", message="Request is not valid UTF-8 JSON.")
        if spec is None:
            return Failure(kind=ErrorKind.REQUEST, code="unknown_model", message="Select a registered model.")
        model = spec.model
        if model.provider not in self.providers:
            return Failure(kind=ErrorKind.PROTECTION, code="provider_disabled", message="Provider is disabled for this runtime.")
        if ((request.tools and not model.supports_tools) or (request.json_schema is not None and not model.supports_json_schema)):
            return Failure(kind=ErrorKind.REQUEST, code="unsupported_mode", message="The model does not support the requested output mode.")
        estimated_tokens = request_bytes + request.max_output_tokens + 256
        if estimated_tokens > min(model.context_tokens, 16_384):
            return Failure(kind=ErrorKind.REQUEST, code="request_too_large", message="Request exceeds the controlled input budget.")
        return None

    async def infer(self, request: InferenceRequest, *, evaluation_diagnostics: bool = False,
                    trace_id: UUID | None = None) -> InferenceResult:
        started = time.perf_counter()
        trace_id = trace_id or uuid4()
        spec = POOL.get(request.model)
        model = spec.model if spec else None
        provider_name = model.provider if model else None
        trace = Trace(trace_id=trace_id, started_at=datetime.now(timezone.utc), elapsed_ms=0.0,
                      model=model.id if model else None, provider=provider_name, outcome="started")
        await self.store.write_trace(trace)
        reply: ProviderReply | None = None
        output: Completion | None = None
        attempted = False
        try:
            serialized = request.model_dump_json()
            request_bytes = len(serialized.encode("utf-8"))
        except (ValueError, UnicodeError, RecursionError):
            serialized, request_bytes = "", 0
        failure = self.preflight(request, spec, request_bytes)
        if self.has_credential(serialized):
            failure = Failure(kind=ErrorKind.REQUEST, code="sensitive_input", message="Remove credential-like input before inference.")
        try:
            if failure is None and provider_name is not None:
                slot = self.slots[provider_name]
                try:
                    async with asyncio.timeout(self.settings.queue_timeout_seconds):
                        await slot.acquire()
                except TimeoutError:
                    failure = Failure(kind=ErrorKind.PROTECTION, code="concurrency_limit", message="Provider concurrency limit is busy.")
                else:
                    try:
                        if provider_name == ProviderName.GROQ:
                            reserve = request_bytes + request.max_output_tokens + 256
                            denied = await self.store.reserve_groq(trace_id, reserve, self.settings)
                            if denied:
                                failure = Failure(kind=ErrorKind.PROTECTION, code=denied, message="Groq admission budget is unavailable.")
                        if failure is None:
                            attempted = True
                            reply = await self.providers[provider_name].infer(request)
                            failure = reply.error
                            if failure and failure.code == "invalid_tool_arguments" and not evaluation_diagnostics:
                                failure = failure.model_copy(update={"code": "invalid_model_output"})
                            if provider_name == ProviderName.GROQ:
                                await self.store.finalize_groq(trace_id, reply.usage.total_tokens if reply.usage else None, quota_pause(reply))
                            if reply.response is not None and failure is None:
                                try:
                                    output = self.validate_completion(request, reply.response)
                                except ValidationProblem as invalid:
                                    failure = Failure(kind=ErrorKind.MODEL_VALIDATION,
                                                      code=invalid.category.value if evaluation_diagnostics else "output_validation_failed",
                                                      message="Assistant output failed local validation.")
                                except (ValueError, UnicodeError, RecursionError):
                                    failure = Failure(kind=ErrorKind.MODEL_VALIDATION, code="output_validation_failed",
                                                      message="Assistant output failed local validation.")
                    finally:
                        slot.release()
        except asyncio.CancelledError:
            await self.store.write_trace(trace.model_copy(update={
                "outcome": "error", "provider_attempted": attempted,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
                "error": Failure(kind=ErrorKind.REQUEST, code="cancelled", message="Request was cancelled."),
            }))
            raise
        usage = reply.usage if reply else None
        timings = reply.timings if reply else None
        quota = reply.quota if reply else None
        cost = Cost(estimated_equivalent_usd=spec.estimate_usd(usage) if spec else None)
        status = "error" if failure else "success"
        await self.store.write_trace(trace.model_copy(update={
            "outcome": status, "provider_attempted": attempted, "error": failure, "usage": usage,
            "timings": timings, "quota": quota, "cost": cost,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
        }))
        return InferenceResult(trace_id=trace_id, model=trace.model, provider=provider_name, status=status,
                               response=output, error=failure, usage=usage, timings=timings, quota=quota, cost=cost)

    async def trace(self, trace_id: UUID) -> Trace | None:
        return await self.store.read_trace(trace_id)


@asynccontextmanager
async def open_engine(settings: Settings, *, groq_transport: httpx.AsyncBaseTransport | None = None,
                      ollama_transport: httpx.AsyncBaseTransport | None = None) -> AsyncIterator[Engine]:
    store = SQLiteStore(settings.db_path)
    await store.initialize()
    async with AsyncExitStack() as stack:
        timeout = settings.request_timeout_seconds
        ollama = await stack.enter_async_context(httpx.AsyncClient(
            base_url=settings.ollama_url, transport=ollama_transport, timeout=timeout, trust_env=False,
        ))
        providers: dict[ProviderName, Provider] = {ProviderName.OLLAMA: OllamaProvider(ollama, timeout)}
        if settings.groq_enabled:
            assert settings.groq_api_key is not None
            groq = await stack.enter_async_context(httpx.AsyncClient(
                base_url=GROQ_ORIGIN, transport=groq_transport, timeout=timeout, trust_env=False,
                headers={"Authorization": f"Bearer {settings.groq_api_key.get_secret_value()}"},
            ))
            providers[ProviderName.GROQ] = GroqProvider(groq, timeout)
        yield Engine(settings, store, providers)
