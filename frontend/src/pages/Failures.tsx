import { CountChart } from '../charts'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { A, D, type Trends, type RouteMetrics, type EvalRun, type Evaluation, type Page, type Experiment, type ExperimentDetail, useData } from '../api'
import { count, label, model, rateWithSample, time } from '../format'
import { Badge, Data, Field, Heading, Panel, Table } from '../ui'

export default function Failures() {
  const [runId, setRunId] = useState('')
  const [experimentId, setExperimentId] = useState('')
  const trends = useData<Trends>(`${D}/trend`)
  const routing = useData<RouteMetrics>(`${A}/recovery`)
  const runs = useData<Page<EvalRun>>(`${D}/evaluation-runs?limit=30`)
  const results = useData<Evaluation>(`/v1/evaluations/${runId}/results`, !!runId)
  const experiments = useData<Page<Experiment>>(`${A}/experiments`)
  const experiment = useData<ExperimentDetail>(`${A}/experiments/${experimentId}?limit=1`, !!experimentId)
  return <>
    <Heading title="Failures" text="Inspect runtime categories, recovery effectiveness, and offline evaluation findings." />
    <div className="stack">
      <Panel title="Operational failure categories" description="Inference traces and linked routing validation">
        <Data query={trends}>{data => {
          const totals: Record<string, number> = {}
          Object.values(data.model_failures).forEach(group => Object.entries(group).forEach(([key, n]) => { totals[key] = (totals[key] ?? 0) + n }))
          return <CountChart title="Operational failure categories" values={Object.entries(totals).sort((a, b) => b[1] - a[1])
            .map(([key, value]) => ({ name: label(key), value }))} />
        }}</Data>
      </Panel>
      <Panel title="Failure frequency by model">
        <Data query={trends}>{data => <Table columns={['Model', 'Failure category', 'Count', 'Evidence']}
          rows={Object.entries(data.model_failures).flatMap(([id, values]) => Object.entries(values).map(([key, n]) => [
            model(id), label(key), count(n), <Link className="text-link" to={`/traces?model=${encodeURIComponent(id)}&failure=${key}`}>Inspect traces</Link>,
          ]))} />}</Data>
      </Panel>
      <Panel title="Recovery by initial failure" description="Valid recovery divided by attempted recovery among persisted routes">
        <Data query={routing}>{data => <Table columns={['Initial failure', 'Opportunities', 'Attempted', 'Runtime valid', 'Valid rate']}
          rows={Object.entries(data.recovery_by_failure).map(([key, item]) => [
            label(key), item.opportunities, item.attempted ?? 0, item.runtime_valid ?? 0,
            rateWithSample(item.runtime_valid ?? 0, item.attempted ?? 0),
          ])} />}</Data>
      </Panel>
      <Panel title="Offline evaluation failures" description="Natural and injected outcomes retain their original labels">
        <div className="panel-body"><Data query={runs}>{data => <Field label="Evaluation run"><select value={runId} onChange={event => setRunId(event.target.value)}>
          <option value="">Select a run</option>{data.items.map(run => <option key={run.id} value={run.id}>{label(run.config.selection)} · {time(run.created_at)} · {run.id.slice(0, 8)}</option>)}
        </select></Field>}</Data></div>
        {runId && <Data query={results}>{data => <>
          <Table columns={['Origin', 'Detected by', 'Category', 'Count']} rows={Object.entries(data.failure_statistics).flatMap(([origin, group]) =>
            Object.entries(group).flatMap(([source, cats]) => Object.entries(cats).map(([key, n]) => [<Badge value={origin} tone={origin === 'injected' ? 'info' : 'muted'} />, label(source), label(key), n]))
          )} />
          <div className="panel-body mt-3">Unintended side effects: {count(data.cases.reduce((sum, row) => sum + row.unintended_side_effects, 0))}</div>
          <Table columns={['Task', 'Failures', 'Trace']} rows={data.cases.filter(row => row.failures.length).map(row => [
            row.case_id, row.failures.map(f => label(f.category)).join(', '),
            row.trace_ids[0] ? <Link className="text-link" to={`/traces/${row.trace_ids[0]}`}>Inspect trace</Link> : 'No dispatch',
          ])} />
        </>}</Data>}
      </Panel>
      <Panel title="Controlled experiment failures" description="Replay and live-local research are stored separately from operational traces.">
        <div className="panel-body"><Data query={experiments}>{data => <Field label="Research run"><select value={experimentId} onChange={event => setExperimentId(event.target.value)}>
          <option value="">Select a research run</option>{data.items.map(run => <option key={run.id} value={run.id}>{label(run.mode)} · {time(run.created_at)}</option>)}
        </select></Field>}</Data></div>
        {experimentId && <Data query={experiment}>{data => <Table columns={['Cohort', 'Policy', 'Runtime failure categories', 'Unintended effects']}
          rows={Object.entries(data.run_summary).flatMap(([cohort, group]) => Object.entries(group.policies).map(([policy, row]) => [
            cohort.replace('/', ' / '), label(policy),
            Object.entries(row.runtime_failures).map(([key, n]) => `${label(key)} ${n}`).join(' · ') || 'None recorded', row.side_effects,
          ]))} />}</Data>}
      </Panel>
    </div>
  </>
}
