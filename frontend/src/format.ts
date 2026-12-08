import type { Policy } from './api'

export const count = (value?: number | null) => value == null ? 'Unknown' : new Intl.NumberFormat('en-IN').format(value)
export const pct = (value?: number | null) => value == null ? 'Unknown' : new Intl.NumberFormat('en', {
  style: 'percent', maximumFractionDigits: 1,
}).format(value)
export const ratio = (a: number, b: number) => b > 0 ? a / b : null
export const rateWithSample = (passed: number, sampled: number, empty = 'No attempts') =>
  sampled > 0 ? `${pct(ratio(passed, sampled))} · ${count(passed)}/${count(sampled)}` : `${empty} · n=0`
export const ms = (value?: number | null) => value == null ? 'Unknown' : value >= 1000
  ? `${(value / 1000).toFixed(2)} s` : `${value.toFixed(value < 10 ? 2 : 0)} ms`
export const seconds = (value?: number | null) => value == null ? 'Unknown' : `${Math.round(value)} s`
export const money = (value?: string | number | null, currency = 'USD') => value == null
  ? 'Unknown' : new Intl.NumberFormat('en-IN', { style: 'currency', currency, maximumFractionDigits: currency === 'INR' ? 2 : 8 }).format(Number(value))
export const time = (value: string) => new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
export const label = (value: string) => value.replace(/[_-]+/g, ' ').replace(/^./, char => char.toUpperCase())
export const total = (a?: number | null, b?: number | null) => a == null && b == null ? null : (a ?? 0) + (b ?? 0)
export const models: Record<string, string> = {
  'openai/gpt-oss-20b': 'GPT-OSS 20B', 'openai/gpt-oss-120b': 'GPT-OSS 120B',
  'qwen/qwen3.8-27b': 'Qwen 3.8 27B', 'llama3.2:1b': 'Llama 3.2 1B',
}
export const model = (id?: string | null) => id ? (models[id] ?? id) : '—'
export const policies: Record<Policy, string> = {
  'always-local': 'Always local', 'always-gpt-oss-20b': 'Always GPT-OSS 20B', 'always-gpt-oss-120b': 'Always GPT-OSS 120B',
  'always-qwen': 'Always Qwen', 'same-model-retry': 'Same-model retry', 'fixed-order-fallback': 'Fixed-order fallback',
  'failure-aware-adaptive': 'Failure-aware adaptive',
}
export const policyKeys = Object.keys(policies) as Policy[]
export const pinned: Partial<Record<Policy, string>> = {
  'always-local': 'llama3.2:1b', 'always-gpt-oss-20b': 'openai/gpt-oss-20b',
  'always-gpt-oss-120b': 'openai/gpt-oss-120b', 'always-qwen': 'qwen/qwen3.8-27b',
}
export const faults = ['invalid_json', 'invalid_tool', 'missing_argument', 'malformed_argument',
  'tool_execution_error', 'provider_timeout', 'http_429', 'provider_outage']
