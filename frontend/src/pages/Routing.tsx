import { useState } from 'react'
import { CheckCircle2, GitBranch, RotateCcw, Timer } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { type Policy, type Route, useData } from '../api'
import { count, model, ms, pct, policies, policyKeys, ratio } from '../format'
import RouteFlow from '../RouteFlow'
import { Badge, Data, Field, Heading, Metric, Panel, Table } from '../ui'

function routingSummary(rows: Route[]) {
  const recoveries = rows.flatMap(row => row.attempts.filter(attempt => attempt.action !== 'initial'))
  const durations = rows.map(row => row.output_latency_ms).sort((a, b) => a - b)
  const middle = Math.floor(durations.length / 2)
  const median = durations.length ? (durations[middle] + durations[Math.floor((durations.length - 1) / 2)]) / 2 : null
  return {
    valid: rows.filter(row => row.status === 'success').length,
    recoveryValid: recoveries.filter(attempt => !attempt.failure).length,
    recoveryAttempts: recoveries.length,
    median,
  }
}

export default function Routing() {
  const { id } = useParams()
  const [policy, setPolicy] = useState<Policy | ''>('')
  const history = useData<Route[]>('/v1/routing/history', !id)
  const detail = useData<Route>(`/v1/routing/history/${id}`, Boolean(id))
  return <>
    <Heading title={id ? 'Routing execution' : 'Adaptive routing'}
      text={id ?? 'Inspect selections, policy decisions, recovery, and execution budgets.'}
      actions={id ? <Link className="button" to="/routing">Back to routing history</Link> : <Link className="button" to="/playground">Open playground</Link>} />
    {id ? <Data query={detail}>{route => <RouteFlow key={route.id} route={route} />}</Data> :
      <Data query={history}>{data => {
        const rows = data.filter(route => !policy || route.policy === policy)
        const summary = routingSummary(rows)
        return <div className="stack">
          <section className="metrics routing-metrics" aria-label="Routing summary">
            <Metric title="Routed executions" value={count(rows.length)} icon={GitBranch} note={`Of ${count(data.length)} in recent history`} />
            <Metric title="Runtime success" value={pct(ratio(summary.valid, rows.length))} icon={CheckCircle2}
              note={`${count(summary.valid)}/${count(rows.length)} valid executions`} />
            <Metric title="Recovery success" value={pct(ratio(summary.recoveryValid, summary.recoveryAttempts))} icon={RotateCcw}
              note={`${count(summary.recoveryValid)}/${count(summary.recoveryAttempts)} valid attempts`}
              help="Runtime-valid attempts after the initial route, within the selected policy filter and history window." />
            <Metric title="Median route latency" value={ms(summary.median)} icon={Timer} note={`${count(rows.length)} routed executions`} />
          </section>
          <Panel title="Routing history" description="Summary and table cover the latest 100 persisted executions, filtered by policy." actions={
            <Field label="Policy"><select value={policy} onChange={event => setPolicy(event.target.value as Policy | '')}>
              <option value="">All policies</option>{policyKeys.map(key => <option key={key} value={key}>{policies[key]}</option>)}
            </select></Field>
          }><Table columns={['Execution', 'Policy', 'Initial model', 'Attempts', 'Duration', 'Outcome']}
            rows={rows.map(route => [
              <Link className="text-link mono" to={`/routing/${route.id}`}>{route.id.slice(0, 8)}</Link>,
              policies[route.policy], model(route.attempts[0]?.model), route.attempts.length, ms(route.output_latency_ms), <Badge value={route.status} />,
            ])} /></Panel>
        </div>
      }}</Data>}
  </>
}
