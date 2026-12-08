import { A, D, type Coverage, type TraceMetrics, type ProviderHealth, type Page, type TraceRow, useData } from '../api'
import { count, model, money, seconds, time } from '../format'
import { Badge, Data, Heading, Metric, Panel, Table } from '../ui'
import { Banknote, Braces, Coins, Gauge } from 'lucide-react'

export default function Cost() {
  const overview = useData<TraceMetrics>(`${A}/overview`)
  const usage = useData<Record<string, TraceMetrics>>(`${A}/models`)
  const quota = useData<ProviderHealth>(`${A}/providers`)
  const latest = useData<Page<TraceRow>>(`${D}/traces?provider=groq&limit=50`)
  const baseline = useData<Coverage>(`${A}/benchmarks`)
  return <>
    <Heading title="Cost & quota" text="Track actual expenditure, list-price equivalents, and remaining Groq capacity." />
    <div className="stack">
      <Data query={overview}>{data => <div className="metrics">
        <Metric title="Actual expenditure" value={money(data.actual_spend_inr, 'INR')} note="Recorded provider charges" icon={Banknote} />
        <Metric title="Estimated equivalent" value={money(data.known_estimated_equivalent_usd)} note={`${data.attempts_missing_estimate} dispatches missing estimates`} icon={Coins} />
        <Metric title="Input tokens" value={count(data.reported_input_tokens)} note={`${data.attempts_missing_usage} dispatches missing usage`} icon={Braces} />
        <Metric title="Output tokens" value={count(data.reported_output_tokens)} note="Provider reported" icon={Gauge} />
      </div>}</Data>
      <div className="grid-even">
        <Panel title="Gateway quota" description="Shared rolling reservations for registered Groq models">
          <Data query={quota}>{data => <div className="panel-body">
            <Badge value={data.groq_gateway_quota.paused ? 'paused' : 'enforced'} tone={data.groq_gateway_quota.paused ? 'warn' : 'good'} />
            <dl className="details">
              <div><dt>Minute requests left</dt><dd>{count(data.groq_gateway_quota.minute_requests)}</dd></div>
              <div><dt>Minute reserved tokens left</dt><dd>{count(data.groq_gateway_quota.minute_tokens)}</dd></div>
              <div><dt>Daily requests left</dt><dd>{count(data.groq_gateway_quota.day_requests)}</dd></div>
              <div><dt>Daily reserved tokens left</dt><dd>{count(data.groq_gateway_quota.day_tokens)}</dd></div>
            </dl>
          </div>}</Data>
        </Panel>
        <Panel title="Latest Groq quota headers" description="Historical provider response · reset durations measured at capture">
          <Data query={latest}>{page => {
            const trace = page.items.map(item => item.trace).find(t => t.quota)
            return <div className="panel-body"><dl className="details">
              <div><dt>Requests remaining</dt><dd>{count(trace?.quota?.remaining_requests)}</dd></div>
              <div><dt>Tokens remaining</dt><dd>{count(trace?.quota?.remaining_tokens)}</dd></div>
              <div><dt>Request reset</dt><dd>{seconds(trace?.quota?.request_reset_seconds)}</dd></div>
              <div><dt>Token reset</dt><dd>{seconds(trace?.quota?.token_reset_seconds)}</dd></div>
              <div><dt>Retry after</dt><dd>{seconds(trace?.quota?.retry_after_seconds)}</dd></div>
              <div><dt>Captured at</dt><dd>{trace ? time(trace.started_at) : 'Unknown'}</dd></div>
            </dl></div>
          }}</Data>
        </Panel>
      </div>
      <Panel title="Usage by model" description="Operational traces · reported amounts and coverage">
        <Data query={usage}>{data => <Table columns={['Model', 'Dispatches', 'Input', 'Output', 'Usage unknown', 'Actual INR', 'Equivalent USD', 'Estimate unknown']}
          rows={Object.entries(data).map(([id, m]) => [model(id), m.provider_attempts, count(m.reported_input_tokens), count(m.reported_output_tokens),
            m.attempts_missing_usage, money(m.actual_spend_inr, 'INR'), money(m.known_estimated_equivalent_usd), m.attempts_missing_estimate])} />}</Data>
      </Panel>
      <Panel title="Pending benchmark measurements">
        <Data query={baseline}>{data => <Table columns={['Model', 'Recorded', 'Planned', 'Pending']}
          rows={Object.entries(data.models).map(([id, m]) => [model(id), m.recorded, m.planned, m.pending])} />}</Data>
      </Panel>
    </div>
  </>
}
