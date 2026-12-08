import { ArrowRight } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { Route } from './api'
import { count, label, model, ms, policies } from './format'
import { Badge, Empty, Panel, Table } from './ui'

export default function RouteFlow({ route, simulated = false }: { route: Route; simulated?: boolean }) {
  const [active, setActive] = useState(0)
  const decision = route.decisions[active] ?? route.decisions[0]
  const initial = route.decisions.find(item => item.action === 'initial')
  return <div className="stack">
    <Panel title="Execution flow" description={`${policies[route.policy]} · ${ms(route.output_latency_ms)} total · ${route.attempts.length} logical attempts`}
      actions={<Badge value={route.status} />}>
      <div className="panel-body">
        <p className="muted small my-2">Initial model: {model(initial?.selected_model)}. Select a decision to inspect eligibility and remaining budget.</p>
        {decision ? <>
          <div className="flow" aria-label="Execution decisions">{route.decisions.flatMap((item, idx) => [
            ...(idx ? [<ArrowRight className="flow-arrow" size={15} key={`arrow-${idx}`} />] : []),
            <button className="flow-step" key={idx} type="button" aria-pressed={idx === active} onClick={() => setActive(idx)}>
              <small>Step {item.step} · {label(item.outcome)}</small><strong>{label(item.action)}</strong><span>{model(item.selected_model)}</span>
            </button>,
          ])}</div>
          <dl className="details">
            <div><dt>Selection reason</dt><dd>{label(decision.reason)}</dd></div>
            <div><dt>Runtime validation</dt><dd><Badge value={decision.outcome} /></dd></div>
            <div><dt>Detected failure</dt><dd>{decision.failure ? label(decision.failure) : '—'}</dd></div>
            <div><dt>Decision overhead</dt><dd>{ms(decision.overhead_ms)}</dd></div>
            <div><dt>Eligible models</dt><dd>{decision.eligible_models.map(model).join(', ') || 'None'}</dd></div>
            <div><dt>Task features</dt><dd>{label(decision.features.task_type)} · {decision.features.tool_count} tools · {decision.features.input_bytes} bytes</dd></div>
            <div><dt>Attempts before decision</dt><dd>{count(decision.features.remaining.attempts)}</dd></div>
            <div><dt>Remaining time before decision</dt><dd>{ms(decision.features.remaining.wall_ms)}</dd></div>
          </dl>
          <details className="mt-3"><summary>Rejected models and reasons</summary>
            <Table columns={['Model', 'Reason']} rows={Object.entries(decision.rejected).map(([id, reason]) => [model(id), label(reason)])}
              empty="No candidates were rejected for this decision." />
          </details>
        </> : <Empty text="No routing decision was recorded." />}
      </div>
    </Panel>
    <Panel title="Attempts" description="Provider and validation outcomes for dispatched and simulated attempts">
      <Table columns={['Step', 'Model', 'Action', 'Failure', 'Duration', 'Input / output', 'Trace']} rows={route.attempts.map(attempt => [
        attempt.step, model(attempt.model), label(attempt.action), attempt.failure ? <span title={attempt.failure.diagnostic}>{label(attempt.failure.category)}</span> : '—',
        ms(attempt.elapsed_ms), `${count(attempt.usage?.input_tokens)} / ${count(attempt.usage?.output_tokens)}`,
        attempt.trace_id && !simulated ? <Link className="text-link mono" to={`/traces/${attempt.trace_id}`}>{attempt.trace_id.slice(0, 8)}</Link>
          : simulated ? 'Simulated' : 'No dispatch',
      ])} />
    </Panel>
    <Panel title="Final execution budget" actions={<Badge value={route.status} />}><div className="panel-body"><dl className="details">
      <div><dt>Attempts remaining</dt><dd>{count(route.remaining.attempts)}</dd></div>
      <div><dt>Steps remaining</dt><dd>{count(route.remaining.workflow_steps)}</dd></div>
      <div><dt>Input reservation remaining</dt><dd>{count(route.remaining.input_reservation_tokens)}</dd></div>
      <div><dt>Output reservation remaining</dt><dd>{count(route.remaining.output_reservation_tokens)}</dd></div>
      <div><dt>Time remaining</dt><dd>{ms(route.remaining.wall_ms)}</dd></div>
      <div><dt>Final failure</dt><dd>{route.failure ? route.failure.diagnostic : '—'}</dd></div>
    </dl></div></Panel>
  </div>
}
