import { ActivityChart, CountChart } from '../charts'
import { Activity, ArrowRight, Blocks, CheckCircle2, CircleDollarSign, Coins, Gauge, RotateCcw, Timer } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { A, D, type Coverage, type Page, type ProviderHealth, type RouteMetrics, type TraceMetrics, type TraceRow, type Trends, useData, withQuery } from '../api'
import { count, label, model, money, ms, pct, ratio, time, total } from '../format'
import { Badge, Data, Field, Heading, Metric, Panel, Progress, Table, TraceTable } from '../ui'

export default function Overview() {
  const [period, setPeriod] = useState('all')
  const [since, setSince] = useState<string>()
  const overview = useData<TraceMetrics>(withQuery(`${A}/overview`, { since }))
  const baseline = useData<Coverage>(`${A}/benchmarks`)
  const recovery = useData<RouteMetrics>(`${A}/recovery`)
  const models = useData<Record<string, TraceMetrics>>(withQuery(`${A}/models`, { since }))
  const health = useData<ProviderHealth>(`${A}/providers`)
  const trend = useData<Trends>(withQuery(`${D}/trend`, { since, bucket: period === '7d' ? 'day' : 'hour' }))
  const recent = useData<Page<TraceRow>>(withQuery(`${D}/traces`, { limit: 6, since }))
  const failures = useData<Page<TraceRow>>(withQuery(`${D}/traces`, { limit: 5, failed: 'true', since }))
  return <>
    <Heading title="Overview" text="Inference, reliability, and benchmark coverage across your model pool." actions={<>
      <Field label="Trace window"><select value={period} onChange={event => {
        const value = event.target.value
        setPeriod(value)
        setSince(value === 'all' ? undefined : new Date(Date.now() - (value === '24h' ? 1 : 7) * 86_400_000).toISOString())
      }}><option value="all">All recorded</option><option value="24h">Last 24 hours</option><option value="7d">Last 7 days</option></select></Field>
      <Link className="button" to="/playground">Open playground <ArrowRight size={14} /></Link>
    </>} />
    <div className="stack">
      <div className="metrics">
        <Data query={overview}>{data => <>
          <Metric title="Inference requests" value={count(data.traces)} note={`${count(data.provider_attempts)} provider dispatches`} icon={Activity} help="Inference traces include attempts stopped by gateway or model validation." />
          <Metric title="Median latency" value={ms(data.trace_latency.median_ms)} note={`p95 ${ms(data.trace_latency.p95_ms)} · ${count(data.trace_latency.n)} observations`} icon={Timer} />
          <Metric title="Reported tokens" value={count(total(data.reported_input_tokens, data.reported_output_tokens))} note={`${data.attempts_missing_usage} dispatches missing usage`} icon={Blocks} help="Sum of provider-reported input and output tokens. Missing usage is excluded." />
          <Metric title="Actual expenditure" value={money(data.actual_spend_inr, 'INR')} note="Recorded trace spend" icon={CircleDollarSign} />
          <Metric title="Equivalent cost" value={money(data.known_estimated_equivalent_usd)} note={`${data.attempts_missing_estimate} dispatches without an estimate`} icon={Coins} help="List-price equivalent for reported usage. Actual expenditure is recorded separately." />
        </>}</Data>
        <Data query={baseline}>{data => {
          const records = Object.values(data.models)
          const seen = records.reduce((sum, item) => sum + item.recorded, 0)
          const planned = records.reduce((sum, item) => sum + item.planned, 0)
          return <>
            <Metric title="Benchmark task success" value={pct(ratio(records.reduce((sum, item) => sum + item.passed, 0), seen))}
              note={`Across ${seen} measured pairs · all history`} icon={CheckCircle2} help="Offline task correctness across recorded fixed-model baseline pairs, which have unequal model coverage." />
            <Metric title="Benchmark coverage" value={`${seen} / ${planned}`} note={`${planned - seen} model–task pairs pending`} icon={Gauge} />
          </>
        }}</Data>
        <Data query={recovery}>{data => <Metric title="Recovery success" value={pct(ratio(data.recovery_validated, data.recovery_attempted))}
          note={`${data.recovery_validated} / ${data.recovery_attempted} attempts · all history`} icon={RotateCcw} help="Runtime-valid recovery attempts across persisted routes. Offline task correctness is scored separately." />}</Data>
      </div>
      <div className="grid-2">
        <Panel title="Request activity" description={`Recorded requests and validation or provider failures · ${period === '7d' ? 'daily' : 'hourly'} buckets`}>
          <Data query={trend}>{data => <ActivityChart values={data.days} />}</Data>
        </Panel>
        <Panel title="Model usage" description="Dispatched inference requests by model">
          <Data query={models}>{data => <CountChart title="Provider dispatches by model" values={Object.entries(data).map(([id, item]) => ({ name: model(id), value: item.provider_attempts }))} />}</Data>
        </Panel>
      </div>
      <div className="grid-even">
        <Panel title="Provider health" description="Read-only discovery from the local gateway">
          <Data query={health}>{data => <div className="panel-body row-list">{data.models.map(item => <div key={item.model.id}>
            <div><strong>{model(item.model.id)}</strong><p>{label(item.model.provider)}</p></div><Badge value={item.availability} />
          </div>)}</div>}</Data>
        </Panel>
        <Panel title="Benchmark completion" description="Distinct model–task pairs" actions={<Link className="button compact" to="/evaluations">Evaluations <ArrowRight size={13} /></Link>}>
          <Data query={baseline}>{data => <div className="panel-body row-list">{Object.entries(data.models).map(([id, item]) => <div key={id}>
            <div className="w-full"><div className="flex justify-between gap-2"><strong>{model(id)}</strong><span className="muted">{item.recorded} / {item.planned}</span></div>
              <Progress value={item.recorded} max={item.planned} title={`${model(id)} coverage`} /></div>
          </div>)}</div>}</Data>
        </Panel>
      </div>
      <Panel title="Recent execution traces" actions={<Link className="button compact" to="/traces">All traces <ArrowRight size={13} /></Link>}>
        <Data query={recent}>{data => <TraceTable items={data.items} brief />}</Data>
      </Panel>
      <Panel title="Recent failures" actions={<Link className="button compact" to="/failures">Inspect failures <ArrowRight size={13} /></Link>}>
        <Data query={failures}>{data => <Table columns={['Trace ID', 'Model', 'Failure', 'Timestamp']} rows={data.items.map(row => [
          <Link className="mono text-link" to={`/traces/${row.trace.trace_id}`}>{row.trace.trace_id.slice(0, 8)}</Link>,
          model(row.trace.model), row.failure ? label(row.failure.category) : 'Unknown', time(row.trace.started_at),
        ])} />}</Data>
      </Panel>
    </div>
  </>
}
