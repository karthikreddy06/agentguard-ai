import { useState } from 'react'
import { A, D, type Experiment, type ExperimentDetail, type Historical, type Page, type Policy, type RouteMetrics, useData, withQuery } from '../api'
import { PolicyRateChart, type PolicyRateDatum } from '../charts'
import { count, label, money, ms, pct, policies, policyKeys, rateWithSample, ratio } from '../format'
import { Data, Empty, Field, Heading, Panel, Table } from '../ui'

type Source = 'replay' | 'live_local' | 'historical' | 'operational'

function rateRows<T>(rows: Partial<Record<Policy, T>> | undefined, read: (row: T) => PolicyRateDatum) {
  return policyKeys.map(policy => {
    const row = rows?.[policy]
    return { name: policies[policy], sample: row === undefined ? undefined : read(row) }
  })
}

export default function Policies() {
  const [source, setSource] = useState<Source>('replay')
  const [cohort, setCohort] = useState('development/fault')
  const historical = useData<Historical>(`${D}/historical-pilot`)
  const runtime = useData<Record<string, RouteMetrics>>(`${A}/policies`, source === 'operational')
  const research = useData<Page<Experiment>>(withQuery(`${A}/experiments`, { mode: source, limit: 1 }), source === 'replay' || source === 'live_local')
  const id = research.data?.items[0]?.id
  const experiment = useData<ExperimentDetail>(`${A}/experiments/${id}?limit=1`, Boolean(id) && (source === 'replay' || source === 'live_local'))
  const current = experiment.data?.run_summary[cohort]
  const adaptive = current?.policies['failure-aware-adaptive']
  const fixed = current?.policies['fixed-order-fallback']
  const pair = current?.paired_adaptive_vs['fixed-order-fallback']
  const tie = adaptive && fixed && pair?.absolute_difference === 0 && adaptive.passed === fixed.passed && adaptive.tasks === fixed.tasks
  const unavailable = 'Unmeasured'
  return <>
    <Heading title="Policy comparison" text="Compare routing behavior within each evidence source and benchmark split." actions={
      <Field label="Evidence source"><select value={source} onChange={event => setSource(event.target.value as Source)}>
        <option value="replay">Controlled replay</option><option value="live_local">Live-local experiment</option>
        <option value="historical">Historical live pilot</option><option value="operational">Operational routing</option>
      </select></Field>
    } />
    <div className="stack">
      {(source === 'replay' || source === 'live_local') && <Data query={research}>{runs => runs.items.length === 0
        ? <Empty text="No recorded experiment for this evidence source." />
        : <Data query={experiment}>{data => <div className="stack">
          {tie && <div className="notice" role="status">Adaptive routing and fixed fallback tied at {adaptive.passed}/{adaptive.tasks} successful tasks in this {label(cohort.split('/')[0])} cohort.</div>}
          <Panel title="Task and recovery outcomes" description={`${label(source)} · seed ${data.metadata.seed} · ${data.metadata.dataset}`} actions={
            <Field label="Cohort"><select value={cohort} onChange={event => setCohort(event.target.value)}>
              {Object.keys(data.run_summary).map(key => <option key={key} value={key}>{key.split('/').map(label).join(' · ')}</option>)}
            </select></Field>
          }>
            <PolicyRateChart outcomeLabel="Task success" values={rateRows(current?.policies, row => ({
              outcome: [row.passed, row.tasks], recovery: [row.recoveries.runtime_valid, row.recoveries.attempted],
            }))} />
            <Table columns={['Policy', 'Task success', 'Recovery', 'Median E2E', 'p95 E2E', 'Attempts', 'Tokens in / out', 'Equivalent USD / pass', 'Decision p95', 'Families']}
              rows={policyKeys.map(key => {
                const row = data.run_summary[cohort]?.policies[key]
                return row ? [policies[key], `${row.passed}/${row.tasks} · ${pct(ratio(row.passed, row.tasks))}`,
                  rateWithSample(row.recoveries.runtime_valid, row.recoveries.attempted),
                  ms(row.latency.median_ms), `${ms(row.latency.p95_ms)}${row.latency.p95_small_sample ? ' · small n' : ''}`,
                  row.logical_attempts, `${count(row.reported_tokens.input_tokens)} / ${count(row.reported_tokens.output_tokens)}`,
                  money(row.known_estimated_usd_per_success), ms(row.decision_overhead.p95_ms), row.families]
                  : [policies[key], ...Array(9).fill(unavailable)]
              })} />
          </Panel>
          <Panel title="Paired comparison against adaptive" description="Family-weighted outcome differences and paired family-bootstrap intervals">
            <Table columns={['Comparator', 'Pairs', 'Cases', 'Families', 'Absolute difference', 'Relative difference', '95% interval']}
              rows={Object.entries(current?.paired_adaptive_vs ?? {}).map(([key, entry]) => [
                policies[key as keyof typeof policies], entry.pairs, entry.independent_cases, entry.families,
                entry.absolute_difference == null ? 'Unknown' : `${(entry.absolute_difference * 100).toFixed(2)} pp`,
                pct(entry.relative_difference), entry.bootstrap_95_interval?.map(v => `${(v * 100).toFixed(2)} pp`).join(' to ') ?? 'Insufficient families',
              ])} />
          </Panel>
        </div>}</Data>
      }</Data>}
      {source === 'historical' && <Panel title="Historical natural development pilot" description="Live model generations from the versioned Phase 3 export">
        <Data query={historical}>{data => data.available ? <>
          <PolicyRateChart outcomeLabel="Task success" values={rateRows(data.policies, row => ({
            outcome: [row.passed, row.tasks], recovery: [row.runtime_recoveries, row.recovery_attempts],
          }))} />
          <Table columns={['Policy', 'Success', 'Recovery', 'Median E2E', 'Attempts', 'Tokens in / out', 'Equivalent USD / pass', 'Decision median']}
          rows={policyKeys.map(key => {
            const row = data.policies[key]
            return row ? [policies[key], rateWithSample(row.passed, row.tasks, 'No outcomes'),
              rateWithSample(row.runtime_recoveries, row.recovery_attempts), ms(row.median_ms),
              row.logical_attempts, `${count(row.input_tokens_reported)} / ${count(row.output_tokens_reported)}`,
              money(row.known_estimated_usd_per_success), ms(row.median_decision_ms)] : [policies[key], ...Array(7).fill(unavailable)]
          })} /></> : <Empty text="The historical export is unavailable." />}</Data>
      </Panel>}
      {source === 'operational' && <Panel title="Operational routing outcomes" description="Runtime validation across persisted execution history">
        <Data query={runtime}>{data => <>
          <PolicyRateChart outcomeLabel="Runtime validity" values={rateRows<RouteMetrics>(data, row => ({
            outcome: [row.runtime_successes, row.executions], recovery: [row.recovery_validated, row.recovery_attempted],
          }))} />
          <Table columns={['Policy', 'Valid executions', 'Valid recoveries', 'Attempts', 'Median E2E', 'Decision p95']}
          rows={policyKeys.map(key => {
            const row = data[key]
            return row ? [policies[key], rateWithSample(row.runtime_successes, row.executions, 'No outcomes'),
              rateWithSample(row.recovery_validated, row.recovery_attempted), row.logical_attempts,
              ms(row.latency.median_ms), ms(row.decision_overhead.p95_ms)] : [policies[key], ...Array(5).fill(unavailable)]
          })} /></>}</Data>
      </Panel>}
      <Panel title="Research target assessment" description="Cost and success targets use the historical paired live pilot. Timing uses the selected experiment cohort.">
        <Data query={historical}>{data => {
          const base = data.policies['always-gpt-oss-120b']
          const candidate = data.policies['failure-aware-adaptive']
          const savings = base?.known_estimated_usd_per_success && candidate?.known_estimated_usd_per_success
            ? 1 - Number(candidate.known_estimated_usd_per_success) / Number(base.known_estimated_usd_per_success) : null
          const retention = base && candidate && base.passed > 0 ? (candidate.passed / candidate.tasks) / (base.passed / base.tasks) : null
          const overhead = adaptive?.decision_overhead.p95_ms
          return <Table columns={['Target', 'Observed', 'Evidence']}
            rows={[
              ['≥30% lower equivalent cost per pass', pct(savings), candidate ? `Historical live pilot · n=${candidate.tasks}` : unavailable],
              ['≥95% of GPT-OSS 120B success', pct(retention), base ? `Historical live pilot · n=${base.tasks}` : unavailable],
              ['<50 ms decision overhead', ms(overhead), overhead == null ? 'Select an experiment cohort' : `${label(source)} · adaptive decision p95`],
              ['₹0 actual expenditure', money(candidate?.actual_spend_inr, 'INR'), candidate ? 'Historical live pilot' : unavailable],
            ]} />
        }}</Data>
      </Panel>
    </div>
  </>
}
