import { useQueryClient } from '@tanstack/react-query'
import { FlaskConical, Play } from 'lucide-react'
import { type FormEvent, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { A, D, api, type PlayResult, type Policy, type ProviderHealth, useData } from '../api'
import { count, faults, label, model, models, money, ms, policies, policyKeys } from '../format'
import RouteFlow from '../RouteFlow'
import { Badge, Data, Empty, ErrorBox, Field, Heading, Panel } from '../ui'

type Mode = 'manual' | 'adaptive' | 'simulated'
type Format = 'text' | 'json' | 'workflow'
const starter = '{\n  "type": "object",\n  "properties": { "status": { "type": "string" } },\n  "required": ["status"],\n  "additionalProperties": false\n}'
const compatibleFaults = (format: Format) => faults.filter(fault => {
  if (fault === 'invalid_json') return format === 'json'
  if (['invalid_tool', 'missing_argument', 'malformed_argument', 'tool_execution_error'].includes(fault)) return format === 'workflow'
  return true
})

export default function Playground() {
  const [mode, setMode] = useState<Mode>('manual')
  const [format, setFormat] = useState<Format>('text')
  const [family, setFamily] = useState('orders')
  const [fault, setFault] = useState('')
  const [policy, setPolicy] = useState<Policy>('failure-aware-adaptive')
  const [selected, setSelected] = useState('llama3.2:1b')
  const [prompt, setPrompt] = useState('Reply with READY.')
  const [schema, setSchema] = useState(starter)
  const [maxOutput, setMaxOutput] = useState(64)
  const [attempts, setAttempts] = useState(2)
  const [wall, setWall] = useState(15000)
  const [inputBudget, setInputBudget] = useState(4000)
  const [outputBudget, setOutputBudget] = useState(256)
  const [confirmed, setConfirmed] = useState(false)
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState<PlayResult>()
  const [error, setError] = useState<unknown>()
  const abort = useRef<AbortController | null>(null)
  const client = useQueryClient()
  const providers = useData<ProviderHealth>(`${A}/providers`)
  const cloud = mode === 'manual' ? selected !== 'llama3.2:1b' : mode === 'adaptive' && policy !== 'always-local'
  const liveDisabled = mode === 'manual' && providers.data?.models.find(m => m.model.id === selected)?.availability === 'disabled'
  useEffect(() => () => abort.current?.abort(), [])

  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (abort.current || (cloud && !confirmed)) return
    setError(undefined); setResult(undefined)
    const controller = new AbortController()
    abort.current = controller; setPending(true)
    try {
      const budget = { attempts, wall_ms: wall, input_tokens: inputBudget, output_tokens: outputBudget, workflow_steps: 1, recoveries_per_step: 1 }
      const body = mode === 'simulated' ? { family, format, fault: fault || null, policy, budget } : {
        request: { model: selected, messages: [{ role: 'user', content: prompt }], max_output_tokens: maxOutput,
          ...(format === 'json' ? { json_schema: JSON.parse(schema) } : {}) },
        mode, allow_cloud: confirmed, policy, budget,
      }
      const endpoint = mode === 'simulated' ? 'sandbox' : 'playground'
      setResult(await api<PlayResult>(`${D}/${endpoint}`, controller.signal, body))
      if (mode !== 'simulated') void client.invalidateQueries()
    } catch (e) {
      setError(controller.signal.aborted ? new Error('Stopped waiting for the response. A dispatched request may still complete.') : e)
    } finally {
      abort.current = null; setPending(false)
    }
  }

  const response = result?.result.response
  return <>
    <Heading title="Playground" text="Run controlled inference, structured output checks, or isolated simulated workflows." />
    <div className="stack">
      <div className="grid-even">
        <Panel title="Request" description="Cloud requests require an explicit confirmation and execution action.">
          <form className="panel-body stack" onSubmit={event => { void run(event) }}>
            <div className="form-grid">
              <Field label="Execution mode"><select value={mode} onChange={event => {
                const value = event.target.value as Mode
                setMode(value); setConfirmed(false); setFault('')
                if (value !== 'simulated' && format === 'workflow') setFormat('text')
                if (value === 'simulated') setFormat('workflow')
              }}><option value="manual">Manual model</option><option value="adaptive">Adaptive selection</option><option value="simulated">Simulated sandbox</option></select></Field>
              <Field label="Output format"><select value={format} onChange={event => { setFormat(event.target.value as Format); setFault('') }}>
                <option value="text">Text</option><option value="json">Structured JSON</option>
                {mode === 'simulated' && <option value="workflow">Tool workflow</option>}
              </select></Field>
              {mode !== 'simulated' && <Field label={mode === 'adaptive' ? 'Requested model context' : 'Model'}>
                <select value={selected} onChange={event => { setSelected(event.target.value); setConfirmed(false) }}>
                  {Object.entries(models).map(([id, name]) => <option key={id} value={id}>{name} · {id === 'llama3.2:1b' ? 'Local' : 'Cloud'}</option>)}
                </select></Field>}
              {mode !== 'manual' && <Field label="Routing policy"><select value={policy} onChange={event => {
                setPolicy(event.target.value as Policy); setConfirmed(false)
              }}>{policyKeys.map(id => <option value={id} key={id}>{policies[id]}</option>)}</select></Field>}
              {mode === 'simulated' && format === 'workflow' && <Field label="Workflow"><select value={family} onChange={event => setFamily(event.target.value)}>
                {['orders', 'inventory', 'appointments', 'support', 'shipments'].map(name => <option key={name} value={name}>{label(name)}</option>)}
              </select></Field>}
              {mode === 'simulated' && <Field label="Fault injection"><select value={fault} onChange={event => setFault(event.target.value)}>
                <option value="">None</option>{compatibleFaults(format).map(key => <option key={key} value={key}>{label(key)}</option>)}
              </select></Field>}
            </div>
            {mode !== 'simulated' && <>
              <Field label="Prompt"><textarea required maxLength={12000} value={prompt} onChange={event => setPrompt(event.target.value)} /></Field>
              {format === 'json' && <Field label="JSON object schema"><textarea className="mono" required value={schema} onChange={event => setSchema(event.target.value)} /></Field>}
            </>}
            <details open={mode !== 'manual'}><summary>Execution budget</summary><div className="form-grid mt-2">
              {mode !== 'simulated' && <Field label="Model output tokens"><input type="number" min={1} max={512} value={maxOutput}
                onChange={event => setMaxOutput(event.target.valueAsNumber || 1)} /></Field>}
              {mode !== 'manual' && <>
                <Field label="Total attempts"><input type="number" min="1" max="16" value={attempts} onChange={event => setAttempts(event.target.valueAsNumber || 1)} /></Field>
                <Field label="Wall-clock limit (ms)"><input type="number" min="50" max="120000" value={wall} onChange={event => setWall(event.target.valueAsNumber || 50)} /></Field>
                <Field label="Input reservation tokens"><input type="number" min="1" max="200000" value={inputBudget} onChange={event => setInputBudget(event.target.valueAsNumber || 1)} /></Field>
                <Field label="Output reservation tokens"><input type="number" min="1" max="8192" value={outputBudget} onChange={event => setOutputBudget(event.target.valueAsNumber || 1)} /></Field>
              </>}
            </div></details>
            {mode === 'simulated' && <div className="notice">Isolated mock providers and in-memory tools. The sandbox uses zero live provider calls.</div>}
            {cloud && <label className="check warning"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />Allow possible cloud quota use</label>}
            {liveDisabled && <p className="warning">This model's provider is disabled in the API configuration.</p>}
            <div className="end">
              <button className="button primary" disabled={pending || (cloud && !confirmed) || liveDisabled}>{mode === 'simulated' ? <FlaskConical size={16} /> : <Play size={16} />}
                {pending ? 'Executing…' : mode === 'simulated' ? 'Run simulation' : 'Execute request'}</button>
              {pending && <button type="button" className="button" onClick={() => abort.current?.abort()}>Cancel wait</button>}
            </div>
          </form>
        </Panel>
        <Panel title="Response" actions={result ? <Badge value={result.result.status} /> : undefined}>
          <div className="panel-body stack">
            {error != null && <ErrorBox error={error} />}
            {pending && <p role="status" className="muted">Waiting for execution.</p>}
            {!result && !pending && !error && <Empty text="Execute a request to inspect the response and metrics." />}
            {result?.mode === 'manual' && <>
              {result.result.error && <ErrorBox error={new Error(result.result.error.message)} />}
              <dl className="details">
                <div><dt>Model</dt><dd>{model(result.result.model)}</dd></div>
                <div><dt>Latency</dt><dd>{ms(result.result.timings?.client_ms)}</dd></div>
                <div><dt>Tokens</dt><dd>{count(result.result.usage?.input_tokens)} / {count(result.result.usage?.output_tokens)}</dd></div>
                <div><dt>Actual / equivalent cost</dt><dd>{money(result.result.cost.actual_spend_inr, 'INR')} / {money(result.result.cost.estimated_equivalent_usd)}</dd></div>
              </dl>
              <Link className="text-link" to={`/traces/${result.result.trace_id}`}>Inspect trace</Link>
            </>}
            {response && <pre aria-label="Model response">{response.structured != null ? JSON.stringify(response.structured, null, 2) :
              response.tool_calls.length ? JSON.stringify(response.tool_calls, null, 2) : response.content ?? '[Empty response]'}</pre>}
            {result?.mode === 'simulated' && <div>
              <Badge value="simulated" tone="info" /> <span className="muted">{result.live_provider_calls} live calls</span>
              {result.initial_state != null && <pre aria-label="Simulated state">{JSON.stringify({
                before: result.initial_state, after: result.final_state, mutations: result.mutations,
              }, null, 2)}</pre>}
            </div>}
            {result?.mode === 'adaptive' && <Link className="text-link" to={`/routing/${result.result.id}`}>Open saved routing execution</Link>}
            {!result && <Data query={providers}>{data => <div className="chips">{data.models.map(item =>
              <span className="flex gap-1 items-center" key={item.model.id}>{model(item.model.id)} <Badge value={item.availability} /></span>
            )}</div>}</Data>}
          </div>
        </Panel>
      </div>
      {result && result.mode !== 'manual' && <RouteFlow key={result.result.id} route={result.result} simulated={result.mode === 'simulated'} />}
    </div>
  </>
}
