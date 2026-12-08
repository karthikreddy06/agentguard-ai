import { Activity, AlertCircle, ChevronLeft, ChevronRight, CircleHelp, Database, type LucideIcon } from 'lucide-react'
import { type ReactNode, useEffect, useId, useRef, useState } from 'react'
import type { UseQueryResult } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import type { Page, TraceRow } from './api'
import { count, label, model, ms, policies, time } from './format'

export function Heading({ title, text, actions }: { title: string; text: string; actions?: ReactNode }) {
  return <header className="heading"><div><h1>{title}</h1><p>{text}</p></div>{actions && <div className="heading-actions">{actions}</div>}</header>
}

export function Panel({ title, description, actions, children, className = '' }: {
  title: string; description?: string; actions?: ReactNode; children: ReactNode; className?: string
}) {
  return <section className={`panel ${className}`}><header className="panel-head"><div><h2>{title}</h2>
    {description && <p>{description}</p>}</div>{actions}</header>{children}</section>
}

export function Metric({ title, value, note, icon: Icon = Activity, help }: {
  title: string; value: ReactNode; note?: string; icon?: LucideIcon; help?: string
}) {
  return <article className="metric"><div className="metric-title"><Icon size={16} aria-hidden />{title}
    {help && <span className="hint" tabIndex={0} aria-label={help}><CircleHelp size={13} /><span className="hint-popup">{help}</span></span>}
    </div><strong>{value}</strong>{note && <p>{note}</p>}</article>
}

export function Badge({ value, tone }: { value: string; tone?: 'good' | 'bad' | 'warn' | 'info' | 'muted' }) {
  const color = tone ?? (['success', 'available', 'pass', 'ok', 'completed', 'approved'].includes(value) ? 'good'
    : ['error', 'fail', 'unavailable', 'failed', 'rejected', 'degraded'].includes(value) ? 'bad'
    : ['running', 'partial', 'interrupted', 'started', 'queued'].includes(value) ? 'warn' : 'muted')
  return <span className={`badge ${color}`}><span aria-hidden />{label(value)}</span>
}

export function Empty({ text = 'No records match these filters.' }: { text?: string }) {
  return <div className="empty"><Database size={20} aria-hidden /><p>{text}</p></div>
}

export function ErrorBox({ error, retry }: { error: unknown; retry?: () => void }) {
  return <div className="error" role="alert"><AlertCircle size={18} /><span>{error instanceof Error ? error.message : 'Unable to load the data.'}</span>
    {retry && <button type="button" className="button compact" onClick={retry}>Retry</button>}</div>
}

export function Skeleton() {
  return <div className="skeletons" aria-label="Loading data" role="status"><span /><span /><span /></div>
}

export function Data<T>({ query, children }: { query: UseQueryResult<T, Error>; children: (data: T) => ReactNode }) {
  if (query.isError) return <ErrorBox error={query.error} retry={() => { void query.refetch() }} />
  if (query.data === undefined) return <Skeleton />
  return children(query.data)
}

export function Table({ columns, rows, empty }: { columns: string[]; rows: ReactNode[][]; empty?: string }) {
  const scroller = useRef<HTMLDivElement>(null)
  const scrollId = useId()
  const [edges, setEdges] = useState({ overflow: false, left: false, right: false })
  const hasRows = rows.length > 0
  useEffect(() => {
    const element = scroller.current
    if (!element) return
    function measure() {
      if (!element) return
      const end = element.scrollWidth - element.clientWidth
      const next = { overflow: end > 1, left: element.scrollLeft > 1, right: element.scrollLeft < end - 1 }
      setEdges(previous => previous.overflow === next.overflow && previous.left === next.left && previous.right === next.right ? previous : next)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    const table = element.querySelector('table')
    if (table) observer.observe(table)
    element.addEventListener('scroll', measure, { passive: true })
    measure()
    return () => { observer.disconnect(); element.removeEventListener('scroll', measure) }
  }, [hasRows])

  if (!rows.length) return <Empty text={empty} />
  function scroll(direction: -1 | 1) {
    const element = scroller.current
    if (element) element.scrollBy({ left: direction * Math.max(100, element.clientWidth * .65) })
  }
  return <div className="table-frame" data-overflow={edges.overflow}>
    {edges.overflow && <div className="table-controls">
      <span>Scroll to see more columns</span>
      <div>
        <button type="button" className="icon-button" aria-label="Scroll table left" aria-controls={scrollId}
          disabled={!edges.left} onClick={() => scroll(-1)}><ChevronLeft size={16} /></button>
        <button type="button" className="icon-button" aria-label="Scroll table right" aria-controls={scrollId}
          disabled={!edges.right} onClick={() => scroll(1)}><ChevronRight size={16} /></button>
      </div>
    </div>}
    <div className="table-scroll" id={scrollId} ref={scroller} tabIndex={edges.overflow ? 0 : undefined}
      role={edges.overflow ? 'region' : undefined} aria-label={edges.overflow ? `${columns[0]} table scroll area` : undefined}>
      <table><thead><tr>{columns.map((name, idx) => <th scope="col" key={idx}>{name}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </div>
  </div>
}

export function Pager<T>({ page, move }: { page: Page<T>; move: (offset: number) => void }) {
  return <div className="pager"><span>{page.total ? `${count(page.offset + 1)}–${count(Math.min(page.offset + page.limit, page.total))} of ${count(page.total)}` : '0 results'}</span>
    <button type="button" className="icon-button" aria-label="Previous page" disabled={!page.offset} onClick={() => move(Math.max(0, page.offset - page.limit))}><ChevronLeft size={16} /></button>
    <button type="button" className="icon-button" aria-label="Next page" disabled={page.offset + page.limit >= page.total} onClick={() => move(page.offset + page.limit)}><ChevronRight size={16} /></button>
  </div>
}

export function Field({ label: title, children }: { label: string; children: ReactNode }) {
  return <label className="field"><span>{title}</span>{children}</label>
}

export function Progress({ value, max, title }: { value: number; max: number; title: string }) {
  return <div className="progress" role="progressbar" aria-label={title} aria-valuenow={value} aria-valuemin={0} aria-valuemax={Math.max(1, max)}>
    <span style={{ width: `${max ? Math.min(100, value / max * 100) : 0}%` }} /></div>
}

export function TraceTable({ items, brief = false }: { items: TraceRow[]; brief?: boolean }) {
  const common = ['Trace ID', 'Timestamp', 'Model', 'Provider', ...(brief ? [] : ['Policy']), 'Duration', 'Tokens', 'Validation', ...(brief ? [] : ['Failure', 'Recoveries', 'Outcome'])]
  return <Table columns={common} rows={items.map(({ trace: t, policy, failure, recovery_attempts, final_outcome, validation }) => [
    <Link className="text-link mono" to={`/traces/${t.trace_id}`} title={t.trace_id}>{t.trace_id.slice(0, 8)}</Link>,
    time(t.started_at), model(t.model), t.provider ? label(t.provider) : '—', ...(brief ? [] : [policy ? policies[policy] : '—']),
    ms(t.elapsed_ms), count(t.usage?.total_tokens), validation === 'rejected' ? <Badge value="rejected" /> : <Badge value={validation} />,
    ...(brief ? [] : [failure ? label(failure.category) : '—', count(recovery_attempts), <Badge value={final_outcome} />]),
  ])} />
}
