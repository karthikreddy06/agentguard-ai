import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Play } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  A, D, api, type Benchmarks, type Budget, type CaseResult, type EvalRun, type Evaluation, type Experiment, type ExperimentDetail,
  type Page, type Policy, type RunConfig, type Split, type Task, useData, withQuery,
} from '../api'
import { count, faults, label, model, models, ms, pinned, policies, policyKeys, time } from '../format'
import { Badge, Data, ErrorBox, Field, Heading, Pager, Panel, Progress, Table } from '../ui'

const active = (run?: EvalRun) => run?.state === 'queued' || run?.state === 'running'
const evalPath = '/v1/evaluations'

function save(content: string, name: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = name
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function exportCases(rows: CaseResult[], key: string, csv: boolean) {
  if (!csv) {
    save(JSON.stringify(rows, null, 2), `evaluation-${key}.json`, 'application/json')
    return
  }
  const cell = (value: string | number) => {
    const str = String(value)
    return `"${(/^[=+@\-\t\r]/.test(str) ? "'" + str : str).replace(/"/g, '""')}"`
  }
  const columns = ['task', 'model', 'split', 'status', 'injected', 'latency_ms', 'input_tokens', 'output_tokens', 'unintended_side_effects', 'failures']
  const records = rows.map(r => [r.case_id, r.model, r.split, r.status, String(r.injected), r.latency_ms ?? '',
    r.input_tokens ?? '', r.output_tokens ?? '', r.unintended_side_effects, r.failures.map(f => f.category).join(';')])
  save([columns, ...records].map(row => row.map(cell).join(',')).join('\r\n'), `evaluation-${key}.csv`, 'text/csv')
}

export default function Evaluations() {
  const client = useQueryClient()
  const [selection, setSelection] = useState('pilot')
  const [chosen, setChosen] = useState(['llama3.2:1b'])
  const [policy, setPolicy] = useState<Policy | ''>('')
  const [fault, setFault] = useState('')
  const [seed, setSeed] = useState(7)
  const [confirmed, setConfirmed] = useState(false)
  const [runId, setRunId] = useState('')
  const [until, setUntil] = useState(0)
  const [split, setSplit] = useState<Split | ''>('')
  const [scenario, setScenario] = useState('')
  const [query, setQuery] = useState('')
  const [offset, setOffset] = useState(0)
  const [experimentId, setExperimentId] = useState('')
  const [experimentOffset, setExperimentOffset] = useState(0)
  const benchmark = useData<Benchmarks>('/v1/benchmarks')
  const tasks = useData<{ items: Task[] }>(withQuery(`${D}/benchmark-tasks`, { split }))
  const runs = useData<Page<EvalRun>>(`${D}/evaluation-runs?limit=20`)
  const experimentIndex = useData<Page<Experiment>>(`${A}/experiments?limit=10`)
  const research = useData<ExperimentDetail>(withQuery(`${A}/experiments/${experimentId}`, {
    split, limit: 8, offset: experimentOffset, q: query,
    injected: scenario ? String(scenario === 'injected') : undefined,
  }), !!experimentId)
  const cloud = chosen.some(id => id !== 'llama3.2:1b') || Boolean(policy && policy !== 'always-local')
  const config: RunConfig = { selection, models: chosen, seed, ...(policy ? { policy, allow_cloud: confirmed } : {}),
    ...(fault ? { fault: { kind: fault, seed, percent: 100 } } : {}) }
  const signature = JSON.stringify(config)
  const plan = useMutation({ mutationFn: async (body: RunConfig) => ({
    budget: await api<Budget>(`${evalPath}/plan`, undefined, body), signature: JSON.stringify(body),
  }) })
  const launch = useMutation({
    mutationFn: (body: RunConfig) => api<EvalRun>(evalPath, undefined, body),
    onSuccess: run => {
      client.setQueryData([`${evalPath}/${run.id}`], run)
      setRunId(run.id); setUntil(Date.now() + 180_000); setOffset(0)
      void client.invalidateQueries({ queryKey: [`${D}/evaluation-runs?limit=20`] })
    },
  })
  const run = useQuery({
    queryKey: [`${evalPath}/${runId}`], enabled: !!runId, queryFn: ({ signal }) => api<EvalRun>(`${evalPath}/${runId}`, signal),
    refetchInterval: query => !query.state.error && active(query.state.data) && Date.now() < until ? 1500 : false,
  })
  const results = useData<Evaluation>(`${evalPath}/${runId}/results`, !!runId && Boolean(run.data) && !active(run.data))
  const changeRun = (id: string) => { setRunId(id); setOffset(0); setUntil(Date.now() + 180_000) }
  const match = (id: string, subset: string) => (!split || split === subset) && id.toLowerCase().includes(query.toLowerCase())
  const filtered = results.data?.cases.filter(item => match(item.case_id, item.split) && (!scenario || item.injected === (scenario === 'injected'))) ?? []
  const budget = plan.data?.signature === signature ? plan.data.budget : null
  return <>
    <Heading title="Evaluations" text="Discover benchmark tasks, plan runs, and inspect scored results." />
    <div className="stack">
      <div className="grid-even">
        <Panel title="Benchmark provenance" description="Pinned BFCL and deterministic workflows">
          <Data query={benchmark}>{data => <div className="panel-body">{data.benchmarks.map(item => <div key={item.id}>
            <strong>{item.id}</strong><dl className="details"><div><dt>Catalog</dt><dd>{item.cases} tasks</dd></div>
              <div><dt>Split</dt><dd>{item.splits.development} development · {item.splits.held_out} held-out</dd></div>
              <div><dt>BFCL revision</dt><dd className="mono">{item.bfcl_revision}</dd></div>
              <div><dt>Scoring</dt><dd>{typeof item.scoring === 'string' ? item.scoring : 'Pinned BFCL subset and original workflows'}</dd></div>
            </dl></div>)}</div>}</Data>
        </Panel>
        <Panel title="Plan and launch a run" description="Preview the request budget before dispatch. Routed runs use bounded pilots.">
          <div className="panel-body stack">
            <div className="form-grid">
              <Field label="Selection"><select value={selection} onChange={event => setSelection(event.target.value)}>
                <option value="pilot">Development pilot</option><option value="held_out_pilot">Held-out pilot</option>
                {!policy && <><option value="development">Development</option><option value="held_out">Held-out</option><option value="all">All cases</option></>}
              </select></Field>
              <Field label="Routing policy"><select value={policy} onChange={event => {
                const choice = event.target.value as Policy | ''
                setPolicy(choice); setConfirmed(false)
                if (choice) { setSelection('pilot'); setChosen([pinned[choice] ?? chosen[0] ?? 'llama3.2:1b']) }
              }}><option value="">Fixed model baseline</option>{policyKeys.map(key => <option key={key} value={key}>{policies[key]}</option>)}</select></Field>
              <Field label="Fault scenario"><select value={fault} onChange={event => setFault(event.target.value)}>
                <option value="">Clean</option>{faults.map(key => <option value={key} key={key}>{label(key)}</option>)}</select></Field>
              <Field label="Seed"><input type="number" min="0" max="2147483647" value={seed} onChange={event => setSeed(event.target.valueAsNumber || 0)} /></Field>
            </div>
            {policy ? <Field label={policy === 'failure-aware-adaptive' ? 'Evaluation model label (adaptive selects at runtime)' : 'Model'}>
              <select disabled={!!pinned[policy]} value={chosen[0]} onChange={event => { setChosen([event.target.value]); setConfirmed(false) }}>
                {Object.entries(models).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select></Field> :
              <fieldset className="chips"><legend className="muted mb-1">Models</legend>{Object.entries(models).map(([id, name]) => <label className="check" key={id}>
                <input type="checkbox" checked={chosen.includes(id)} onChange={event => {
                  setChosen(event.target.checked ? [...chosen, id] : chosen.filter(item => item !== id)); setConfirmed(false)
                }} />{name}</label>)}</fieldset>}
            {cloud && <label className="check warning"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />Allow possible cloud quota use</label>}
            <div className="end"><button type="button" className="button" onClick={() => plan.mutate(config)} disabled={!chosen.length || plan.isPending || (cloud && !!policy && !confirmed)}>Plan run</button>
              <button type="button" className="button primary" disabled={!budget || launch.isPending || (cloud && !confirmed) || active(run.data)}
                onClick={() => launch.mutate(config)}><Play size={15} />Start evaluation</button></div>
            {plan.error && <ErrorBox error={plan.error} />}{launch.error && <ErrorBox error={launch.error} />}
            {budget && <div className="notice" role="status">{budget.cases} cases · up to {budget.attempts_upper_bound} attempts · cloud upper bound {budget.cloud_attempts_upper_bound} requests / {count(budget.cloud_reserved_tokens_upper_bound)} reserved tokens</div>}
          </div>
        </Panel>
      </div>
      <Panel title="Runs" description="Persisted evaluation jobs and progress">
        <div className="panel-body"><Data query={runs}>{data => <Field label="Evaluation run"><select value={runId} onChange={event => changeRun(event.target.value)}>
          <option value="">Select a run</option>{run.data && !data.items.some(item => item.id === runId) && <option value={runId}>{runId.slice(0, 8)} · current</option>}
          {data.items.map(item => <option value={item.id} key={item.id}>{label(item.config.selection)} · {time(item.created_at)} · {item.id.slice(0, 8)}</option>)}
        </select></Field>}</Data></div>
        {runId && <Data query={run}>{data => <div className="panel-body">
          <div className="end"><Badge value={data.state} /><span>{data.recorded_cases} / {data.budget.cases} cases</span>
            <button type="button" className="button compact" onClick={() => { setUntil(Date.now() + 180_000); void run.refetch(); void results.refetch() }}>Refresh run</button>
          </div>
          <Progress value={data.recorded_cases} max={data.budget.cases} title="Evaluation progress" />
          {data.note && <p className="muted mt-2">{data.note}</p>}
        </div>}</Data>}
      </Panel>
      <Panel title="Tasks and evaluation results">
        <div className="panel-body filters">
          <Field label="Task ID"><input maxLength={80} placeholder="Filter by task ID" value={query} onChange={event => {
            setQuery(event.target.value); setOffset(0); setExperimentOffset(0)
          }} /></Field>
          <Field label="Dataset split"><select value={split} onChange={event => { setSplit(event.target.value as Split | ''); setOffset(0); setExperimentOffset(0) }}>
            <option value="">All splits</option><option value="development">Development</option><option value="held_out">Held-out</option>
          </select></Field>
          <Field label="Scenario"><select value={scenario} onChange={event => { setScenario(event.target.value); setOffset(0); setExperimentOffset(0) }}>
            <option value="">All scenarios</option><option value="clean">Clean</option><option value="injected">Fault injected</option>
          </select></Field>
          {runId && filtered.length > 0 && <><button type="button" className="button" onClick={() => exportCases(filtered, runId, true)}><Download size={14} /> CSV</button>
            <button type="button" className="button" onClick={() => exportCases(filtered, runId, false)}><Download size={14} /> JSON</button></>}
        </div>
        {runId && !active(run.data) && run.data ? <Data query={results}>{() => <>
          <Table columns={['Task', 'Split', 'Model', 'Status', 'Scenario', 'Checks', 'Duration', 'Unintended changes', 'Trace']} rows={filtered.slice(offset, offset + 10).map(row => [
            row.case_id, label(row.split), model(row.model), <Badge value={row.status} />, row.injected ? label(row.fault ?? 'injected') : 'Clean',
            <details><summary>View checks</summary><ul>{Object.entries(row.checks).map(([name, passed]) =>
              <li key={name}>{label(name)}: {passed == null ? 'N/A' : passed ? 'Pass' : 'Fail'}</li>)}
              {row.failures.map((item, index) => <li key={index} className="warning">{label(item.category)} · {label(item.origin)}</li>)}</ul></details>,
            ms(row.latency_ms), row.unintended_side_effects, row.trace_ids[0] ? <Link className="text-link" to={`/traces/${row.trace_ids[0]}`}>Inspect trace</Link> : '—',
          ])} />
          <Pager page={{ items: [], total: filtered.length, limit: 10, offset }} move={setOffset} />
        </>}</Data> : <Data query={tasks}>{data => {
          const rows = data.items.filter(item => match(item.id, item.split))
          return <><Table columns={['Task', 'Split', 'Family', 'Origin', 'Steps']} rows={rows.slice(offset, offset + 10).map(item =>
            [item.id, label(item.split), label(item.family), item.origin.toUpperCase(), item.steps])} />
            <Pager page={{ items: [], total: rows.length, limit: 10, offset }} move={setOffset} /></>
        }}</Data>}
      </Panel>
      <Panel title="Research trials" description="Recorded replay and live-local policy experiments">
        <div className="panel-body"><Data query={experimentIndex}>{data => <Field label="Research run"><select value={experimentId} onChange={event => {
          setExperimentId(event.target.value); setExperimentOffset(0)
        }}><option value="">Select experiment</option>{data.items.map(item => <option key={item.id} value={item.id}>{label(item.mode)} · {time(item.created_at)}</option>)}</select></Field>}</Data></div>
        {experimentId && <Data query={research}>{data => <>
          <Table columns={['Task', 'Split', 'Policy', 'Scenario', 'Result', 'Side effects']}
            rows={data.items.map(item => [
              item.case_id, label(item.split), policies[item.policy], label(item.scenario), <Badge value={item.passed ? 'pass' : 'fail'} />, item.unintended_changes,
            ])} />
          <Pager page={data} move={setExperimentOffset} />
        </>}</Data>}
      </Panel>
    </div>
  </>
}
