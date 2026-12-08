import { useState } from 'react'
import { Link } from 'react-router-dom'
import { A, D, type Coverage, type ProviderHealth, type Split, type TraceMetrics, type Trends, useData, withQuery } from '../api'
import { count, label, model, ms, pct } from '../format'
import { Badge, Data, Field, Heading, Panel, Progress, Table } from '../ui'

export default function Models() {
  const [split, setSplit] = useState<Split | ''>('')
  const availability = useData<ProviderHealth>(`${A}/providers`)
  const baseline = useData<Coverage>(withQuery(`${A}/benchmarks`, { split }))
  const analytics = useData<Record<string, TraceMetrics>>(`${A}/models`)
  const trend = useData<Trends>(`${D}/trend`)
  return <>
    <Heading title="Models" text="Compare the registered model pool, offline correctness, and operational telemetry." actions={
      <Field label="Benchmark split"><select value={split} onChange={event => setSplit(event.target.value as Split | '')}>
        <option value="">All splits</option><option value="development">Development</option><option value="held_out">Held-out</option>
      </select></Field>
    } />
    <div className="stack">
      <Data query={availability}>{data => <div className="model-grid">{data.models.map(status => {
        const m = status.model
        return <Panel key={m.id} title={model(m.id)} description={m.id} actions={<Badge value={status.availability} />}>
          <div className="panel-body">
            <div className="chips"><Badge value={label(m.provider)} tone="info" /><Badge value={m.role} /></div>
            <dl className="details">
              <div><dt>Declared modes</dt><dd>{['Text', m.supports_tools && 'Tools', m.supports_json_schema && 'JSON schema'].filter(Boolean).join(' · ')}</dd></div>
              <div><dt>Declared context</dt><dd>{count(m.context_tokens)} tokens</dd></div>
              <div><dt>Tool reliability designation</dt><dd>{label(m.tool_reliability)}</dd></div>
              <div><dt>Provider</dt><dd>{label(m.provider)}</dd></div>
            </dl>
          </div>
        </Panel>
      })}</div>}</Data>
      <Panel title="Offline benchmark correctness" description="Measured fixed-model cases · eligible checks have their own denominators">
        <Data query={baseline}>{data => <Table columns={['Model', 'Coverage', 'Task success', 'Tool selection', 'Arguments', 'Schema', 'Abstention', 'Final state', 'Median E2E']}
          rows={Object.entries(data.models).map(([id, m]) => [
            model(id), <div>{m.recorded} / {m.planned} · {m.pending ? `${m.pending} pending` : 'complete'}<Progress title={`${model(id)} coverage`} value={m.recorded} max={m.planned} /></div>,
            `${m.passed} / ${m.evaluated} · ${pct(m.task_success_rate)}`,
            ...['tool_selection', 'arguments', 'schema_compliance', 'abstention', 'final_state'].map(key => {
              const check = m.checks[key]
              return check?.eligible ? `${check.correct} / ${check.eligible}` : 'Unknown'
            }), ms(m.median_end_to_end_ms),
          ])} />}</Data>
      </Panel>
      <Panel title="Operational telemetry" description="Observed dispatches across stored inference traces">
        <Data query={analytics}>{data => <Table columns={['Model', 'Dispatches', 'Median', 'p95', 'Input tokens', 'Output tokens', 'Missing usage']}
          rows={Object.entries(data).map(([id, m]) => [model(id), count(m.provider_attempts), ms(m.trace_latency.median_ms), ms(m.trace_latency.p95_ms),
            count(m.reported_input_tokens), count(m.reported_output_tokens), count(m.attempts_missing_usage)])} />}</Data>
      </Panel>
      <Panel title="Recorded failure distribution" description="Runtime categories by inference model">
        <Data query={trend}>{data => <Table columns={['Model', 'Category', 'Count', 'Evidence']}
          rows={Object.entries(data.model_failures).flatMap(([id, categories]) => Object.entries(categories).map(([key, n]) => [
            model(id), label(key), count(n), <Link to={`/traces?model=${encodeURIComponent(id)}&failure=${key}`} className="text-link">Inspect traces</Link>,
          ]))} />}</Data>
      </Panel>
    </div>
  </>
}
