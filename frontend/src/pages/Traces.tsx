import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { D, type Page, type Trace, type TraceRow, useData, withQuery } from '../api'
import { count, label, model, models, money, ms, policies, policyKeys, time } from '../format'
import { Badge, Data, Field, Heading, Pager, Panel, Table, TraceTable } from '../ui'

function TraceDetail({ id }: { id: string }) {
  const detail = useData<Trace>(`/v1/traces/${encodeURIComponent(id)}`)
  const metadata = useData<Page<TraceRow>>(withQuery(`${D}/traces`, { q: id, limit: 1 }))
  return <>
    <Heading title="Execution trace" text={id} actions={<Link className="button" to="/traces">Back to traces</Link>} />
    <div className="stack"><Data query={detail}>{trace => <>
      <Panel title="Trace metadata" actions={<Badge value={trace.outcome} />}>
        <div className="panel-body"><dl className="details">
          <div><dt>Model</dt><dd>{model(trace.model)}</dd></div><div><dt>Provider</dt><dd>{trace.provider ? label(trace.provider) : 'Unknown'}</dd></div>
          <div><dt>Timestamp</dt><dd>{time(trace.started_at)}</dd></div><div><dt>Elapsed</dt><dd>{ms(trace.elapsed_ms)}</dd></div>
          <div><dt>Input / output tokens</dt><dd>{count(trace.usage?.input_tokens)} / {count(trace.usage?.output_tokens)}</dd></div>
          <div><dt>Actual / equivalent</dt><dd>{money(trace.cost.actual_spend_inr, 'INR')} / {money(trace.cost.estimated_equivalent_usd)}</dd></div>
          <div><dt>Provider dispatch</dt><dd>{trace.provider_attempted ? 'Attempted' : 'No dispatch recorded'}</dd></div>
          <div><dt>Failure</dt><dd>{trace.error ? `${label(trace.error.code)} · ${trace.error.message}` : '—'}</dd></div>
        </dl></div>
      </Panel>
      <Panel title="Execution timeline" description="Recorded lifecycle measurements">
        <Table columns={['Event', 'Detail', 'Duration']} rows={[
          ['Received', time(trace.started_at), '—'],
          ['Provider', trace.provider_attempted ? 'Dispatched' : 'Stopped before dispatch', ms(trace.timings?.client_ms)],
          ['Gateway outcome', <Badge value={trace.outcome} />, ms(trace.elapsed_ms)],
        ]} />
      </Panel>
    </>}</Data>
      <Panel title="Routing and recovery"><Data query={metadata}>{data => {
        const row = data.items[0]
        return <div className="panel-body"><dl className="details">
          <div><dt>Policy</dt><dd>{row?.policy ? policies[row.policy] : 'Direct inference'}</dd></div>
          <div><dt>Final execution outcome</dt><dd>{row ? <Badge value={row.final_outcome} /> : 'Unknown'}</dd></div>
          <div><dt>Failure category</dt><dd>{row?.failure ? label(row.failure.category) : '—'}</dd></div>
          <div><dt>Recovery attempts</dt><dd>{count(row?.recovery_attempts)}</dd></div>
        </dl>{row?.routing_id && <Link className="button mt-3" to={`/routing/${row.routing_id}`}>View routing decisions</Link>}</div>
      }}</Data></Panel>
    </div>
  </>
}

function Explorer() {
  const [search, setSearch] = useSearchParams()
  const [query, setQuery] = useState(search.get('q') ?? '')
  const offset = Math.max(0, Number(search.get('offset')) || 0)
  const data = useData<Page<TraceRow>>(withQuery(`${D}/traces`, {
    q: search.get('q') ?? undefined, model: search.get('model') ?? undefined, provider: search.get('provider') ?? undefined,
    policy: search.get('policy') ?? undefined, outcome: search.get('outcome') ?? undefined,
    failure: search.get('failure') ?? undefined, limit: 15, offset,
  }), true, true)
  function update(key: string, value: string) {
    setSearch(current => {
      const next = new URLSearchParams(current)
      if (key !== 'offset') next.delete('offset')
      if (value) next.set(key, value)
      else next.delete(key)
      return next
    })
  }
  return <>
    <Heading title="Execution traces" text="Search persisted inference metadata and drill into failures or recovery." />
    <Panel title="Trace explorer" description="The trace list contains sanitized execution metadata.">
      <form className="panel-body filters" onSubmit={event => { event.preventDefault(); update('q', query.trim()) }}>
        <Field label="Trace ID"><input value={query} maxLength={64} placeholder="Full ID or prefix" onChange={event => setQuery(event.target.value)} /></Field>
        <button className="button primary">Search</button>
        <Field label="Model"><select value={search.get('model') ?? ''} onChange={event => update('model', event.target.value)}>
          <option value="">All models</option>{Object.entries(models).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select></Field>
        <Field label="Provider"><select value={search.get('provider') ?? ''} onChange={event => update('provider', event.target.value)}>
          <option value="">All providers</option><option value="groq">Groq</option><option value="ollama">Ollama</option>
        </select></Field>
        <Field label="Outcome"><select value={search.get('outcome') ?? ''} onChange={event => update('outcome', event.target.value)}>
          <option value="">All outcomes</option><option value="success">Success</option><option value="error">Error</option><option value="started">Started</option>
        </select></Field>
        <Field label="Policy"><select value={search.get('policy') ?? ''} onChange={event => update('policy', event.target.value)}>
          <option value="">All policies</option>{policyKeys.map(id => <option key={id} value={id}>{policies[id]}</option>)}
        </select></Field>
        {search.get('failure') && <button type="button" className="button" onClick={() => update('failure', '')}>{label(search.get('failure') ?? '')} ×</button>}
        {search.size > 0 && <button type="button" className="button" onClick={() => { setQuery(''); setSearch({}) }}>Clear filters</button>}
      </form>
      <Data query={data}>{page => <><TraceTable items={page.items} /><Pager page={page} move={value => update('offset', String(value))} /></>}</Data>
    </Panel>
  </>
}

export default function Traces() {
  const { id } = useParams()
  return id ? <TraceDetail id={id} /> : <Explorer />
}
