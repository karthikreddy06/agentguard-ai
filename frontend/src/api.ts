import { keepPreviousData, useQuery } from '@tanstack/react-query'

export type Split = 'development' | 'held_out'
export type Provider = 'groq' | 'ollama'
export type Policy = 'always-local' | 'always-gpt-oss-20b' | 'always-gpt-oss-120b' | 'always-qwen'
  | 'same-model-retry' | 'fixed-order-fallback' | 'failure-aware-adaptive'
export type Outcome = 'started' | 'success' | 'error'
type Parameter = string | number | undefined
export type Page<T> = { items: T[]; total: number; limit: number; offset: number }
export type Counts = Record<string, number>
export type Latency = { n: number; median_ms: number | null; p95_ms: number | null; p95_small_sample: boolean }
export type Usage = { input_tokens: number | null; output_tokens: number | null; total_tokens: number | null }
export type Cost = { actual_spend_inr: string; estimated_equivalent_usd: string | null }
export type Quota = {
  requests_per_day: number | null; tokens_per_minute: number | null; remaining_requests: number | null
  remaining_tokens: number | null; request_reset_seconds: number | null; token_reset_seconds: number | null
  retry_after_seconds: number | null
}
type Failure = { code: string; message: string; kind: string; upstream_status: number | null }
export type Issue = { category: string; source: string; origin: 'natural' | 'injected'; severity: string; diagnostic: string; recoverability: string }
export type Trace = {
  trace_id: string; started_at: string; elapsed_ms: number; model: string | null; provider: Provider | null
  outcome: Outcome; provider_attempted: boolean; error: Failure | null; usage: Usage | null; quota: Quota | null
  cost: Cost; timings: { client_ms: number; generation_ms: number | null; provider_ms: number | null; queue_ms: number | null } | null
}
export type TraceRow = {
  trace: Trace; routing_id: string | null; policy: Policy | null; failure: Issue | null
  recovery_attempts: number; validation: string; final_outcome: Outcome
}
export type TraceMetrics = {
  traces: number; status: Partial<Record<Outcome, number>>; provider_attempts: number
  reported_input_tokens: number | null; reported_output_tokens: number | null; attempts_missing_usage: number
  actual_spend_inr: string; known_estimated_equivalent_usd: string | null; attempts_missing_estimate: number
  trace_latency: Latency; provider_latency: Latency
}
export type RouteMetrics = {
  executions: number; runtime_successes: number; logical_attempts: number; provider_attempts: number
  latency: Latency; decision_overhead: Latency; recovery_attempted: number; recovery_validated: number
  recovery_by_failure: Record<string, { opportunities: number; attempted?: number; runtime_valid?: number }>
  failure_categories: Counts
}
export type Model = { id: string; provider: Provider; role: string; supports_tools: boolean; supports_json_schema: boolean; tool_reliability: string; context_tokens: number }
export type ModelStatus = { model: Model; availability: 'available' | 'disabled' | 'unavailable' | 'unknown' }
export type Gateway = { paused: boolean; minute_requests: number; minute_tokens: number; day_requests: number; day_tokens: number }
export type ProviderHealth = { models: ModelStatus[]; groq_gateway_quota: Gateway }
export type Check = { correct: number; eligible: number; rate: number | null }
export type Baseline = {
  recorded: number; planned: number; pending: number; passed: number; evaluated: number; task_success_rate: number | null
  checks: Record<string, Check>; median_end_to_end_ms: number | null; provider_attempts: number
  attempts_missing_usage: number; reported_input_tokens: number | null; reported_output_tokens: number | null
  unintended_side_effects: number; actual_spend_inr: string; estimated_equivalent_usd: string | null
}
export type Coverage = { benchmark: string; split: Split | null; models: Record<string, Baseline> }
export type Trends = { days: Array<{ date: string; requests: number; failures: number }>; model_failures: Record<string, Counts> }
export type Remaining = {
  attempts: number; input_reservation_tokens: number; output_reservation_tokens: number
  wall_ms: number; workflow_steps: number; recovery_attempts_this_step: number
}
export type Decision = {
  step: number; reason: string; selected_model: string | null; eligible_models: string[]; rejected: Record<string, string>
  failure: string | null; action: string; overhead_ms: number; outcome: string
  features: { task_type: string; output_format: string; tool_count: number; schema_nodes: number; input_bytes: number; remaining: Remaining }
}
export type Attempt = Cost & {
  step: number; model: string; action: string; trace_id: string | null; failure: Issue | null
  provider_called: boolean | null; synthetic: boolean; elapsed_ms: number; usage: Usage | null; quota: Quota | null
}
export type Completion = { content: string | null; structured: unknown; tool_calls: Array<{ name: string; arguments: unknown }>; finish_reason: string | null }
export type Route = {
  id: string; policy: Policy; status: 'success' | 'error'; attempts: Attempt[]; decisions: Decision[]
  output_latency_ms: number; remaining: Remaining; failure: Issue | null; response?: Completion | null
}
export type Inference = {
  trace_id: string; model: string; status: 'success' | 'error'; response: Completion | null
  error: Failure | null; usage: Usage | null; cost: Cost; timings: Trace['timings']; quota: Quota | null
}
export type Benchmarks = { benchmarks: Array<{ id: string; cases: number; splits: Counts; bfcl_revision: string; scoring: string }> }
export type Task = { id: string; split: Split; origin: string; family: string; steps: number }
export type RunConfig = {
  selection: string; models: string[]; seed: number; fault?: { kind: string; seed: number; percent: number }
  policy?: Policy; allow_cloud?: boolean
}
export type Budget = {
  cases: number; attempts_upper_bound: number; cloud_attempts_upper_bound: number; cloud_reserved_tokens_upper_bound: number
  local_attempts_upper_bound: number; local_reserved_tokens_upper_bound: number
}
export type EvalRun = {
  id: string; created_at: string; state: 'queued' | 'running' | 'completed' | 'partial' | 'failed' | 'interrupted'
  config: RunConfig; budget: Budget; recorded_cases: number; note: string | null
}
export type CaseResult = {
  case_id: string; split: Split; model: string; status: 'pass' | 'fail' | 'skipped'; injected: boolean; fault: string | null
  checks: Record<string, boolean | null>; failures: Issue[]; latency_ms: number | null; provider_attempts: number
  input_tokens: number | null; output_tokens: number | null; unintended_side_effects: number; trace_ids: string[]
}
export type Evaluation = { cases: CaseResult[]; failure_statistics: Record<string, { runtime: Counts; offline: Counts }> }
export type Experiment = {
  id: string; created_at: string; mode: 'replay' | 'live_local'; seed: number; dataset: string; dataset_revision: string
  plan: Array<{ case_id: string; scenario: string; policy: Policy }>
}
export type ExperimentTrial = {
  case_id: string; family: string; split: Split; policy: Policy; scenario: string; passed: boolean; detected: boolean | null
  checks: Record<string, boolean | null>; unintended_changes: number; routing: Route; failures: Issue[]
}
export type Statistics = {
  tasks: number; passed: number; families: number; side_effects: number
  recoveries: { attempted: number; runtime_valid: number }; logical_attempts: number
  reported_tokens: { input_tokens: number | null; output_tokens: number | null }
  known_estimated_usd_per_success: string | null; missing_usage: number
  latency: Latency; decision_overhead: Latency; runtime_failures: Counts
}
export type Paired = {
  pairs: number; independent_cases: number; families: number; absolute_difference: number | null
  relative_difference: number | null; bootstrap_95_interval: [number, number] | null
}
export type Cohort = {
  policies: Partial<Record<Policy, Statistics>>
  paired_adaptive_vs: Partial<Record<Policy, Paired>>
  by_scenario: Record<string, Partial<Record<Policy, Statistics>>>
}
export type ExperimentDetail = Page<ExperimentTrial> & { metadata: Experiment; run_summary: Record<string, Cohort> }
export type Historical = { available: boolean; policies: Partial<Record<Policy, {
  passed: number; tasks: number; recovery_attempts: number; runtime_recoveries: number; median_ms: number
  median_decision_ms: number; logical_attempts: number; input_tokens_reported: number | null; output_tokens_reported: number | null
  estimated_usd: string | null; known_estimated_usd_per_success: string | null; actual_spend_inr: string
}>> }
export type PlayResult = { mode: 'manual'; result: Inference } | { mode: 'adaptive'; result: Route } | {
  mode: 'simulated'; result: Route; initial_state: unknown; final_state: unknown; mutations: unknown[]; live_provider_calls: number
}

export function withQuery(path: string, values: Record<string, Parameter>) {
  const params = new URLSearchParams()
  Object.entries(values).forEach(([key, value]) => {
    if (value !== undefined && value !== '') params.set(key, String(value))
  })
  return params.size ? `${path}?${params}` : path
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message) }
}

export async function api<T>(path: string, signal?: AbortSignal, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    signal, credentials: 'omit', cache: 'no-store',
    ...(body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  })
  const contentType = response.headers.get('content-type') ?? ''
  if (!contentType.includes('application/json')) throw new ApiError(response.status, 'The local API did not return JSON.')
  const payload = await response.json()
  if (!response.ok) {
    const detail = payload?.error?.message ?? payload?.detail
    throw new ApiError(response.status, typeof detail === 'string' ? detail : `Request failed (HTTP ${response.status}).`)
  }
  return payload as T
}

export function useData<T>(path: string, enabled = true, keepPage = false) {
  return useQuery({ queryKey: [path], queryFn: ({ signal }) => api<T>(path, signal), enabled,
    placeholderData: keepPage ? keepPreviousData : undefined })
}

export const A = '/v1/analytics'
export const D = '/v1/dashboard'
