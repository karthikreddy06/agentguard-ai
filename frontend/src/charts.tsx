import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Trends } from './api'
import { count, rateWithSample, ratio, time } from './format'
import { Empty, Table } from './ui'

export function ActivityChart({ values }: { values: Trends['days'] }) {
  if (!values.length) return <Empty text="No recorded activity in this period." />
  return <><div className="chart-legend"><span><i />Requests</span><span><i />Failures</span></div>
    <div className="chart" aria-label="Requests and failures by time" role="img" data-testid="activity-chart">
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <AreaChart data={values} margin={{ left: -12, right: 16, top: 10, bottom: 1 }}>
          <CartesianGrid stroke="var(--line)" vertical={false} strokeDasharray="3 4" />
          <XAxis dataKey="date" tickFormatter={date => new Intl.DateTimeFormat('en-IN', {
            ...(date.includes('T') ? { hour: 'numeric', minute: '2-digit' } : { day: 'numeric', month: 'short', timeZone: 'UTC' }),
          }).format(new Date(date))} tick={{ fill: 'var(--muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
          <YAxis allowDecimals={false} tick={{ fill: 'var(--muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
          <Tooltip contentStyle={{ background: 'var(--panel)', borderColor: 'var(--line)', color: 'var(--text)' }} labelFormatter={value => time(String(value))} />
          <Area type="linear" dataKey="requests" name="Requests" fill="var(--accent)" fillOpacity={.12} stroke="var(--accent)" strokeWidth={2} isAnimationActive={false} dot={values.length === 1} />
          <Area type="linear" dataKey="failures" name="Failures" fill="var(--danger)" fillOpacity={.07} stroke="var(--danger)" strokeWidth={2} isAnimationActive={false} dot={values.length === 1} />
        </AreaChart>
      </ResponsiveContainer>
    </div><details className="chart-alternative"><summary>View chart data</summary>
      <Table columns={['Bucket', 'Requests', 'Failures']} rows={values.map(row => [time(row.date), count(row.requests), count(row.failures)])} />
    </details></>
}

type Sample = readonly [valid: number, total: number]
export type PolicyRateDatum = { outcome: Sample; recovery: Sample }

function PolicyRateBar({ sample, kind, empty }: { sample?: Sample; kind: 'outcome' | 'recovery'; empty: string }) {
  const rate = sample ? ratio(sample[0], sample[1]) : null
  return <div className={`rate-cell rate-${kind}`} data-state={rate !== null ? 'measured' : 'missing'}>
    <span>{sample ? rateWithSample(...sample, empty) : 'Unmeasured'}</span>
    <div className="rate-track" aria-hidden="true">
      {rate !== null && <div className="rate-fill" style={{ width: `${rate * 100}%` }} />}
    </div>
  </div>
}

export function PolicyRateChart({ values, outcomeLabel }: { values: Array<{ name: string; sample?: PolicyRateDatum }>; outcomeLabel: string }) {
  return <figure className="policy-chart" aria-label="Measured policy outcome rates">
    <figcaption>Bars show rates on the same 0–100% scale. Dashed tracks mark unavailable rates.</figcaption>
    <table>
      <thead><tr><th scope="col">Policy</th><th scope="col">{outcomeLabel}</th><th scope="col">Runtime-valid recovery</th></tr></thead>
      <tbody>{values.map(({ name, sample }) => <tr key={name}>
        <th scope="row">{name}</th>
        <td><PolicyRateBar sample={sample?.outcome} kind="outcome" empty="No outcomes" /></td>
        <td><PolicyRateBar sample={sample?.recovery} kind="recovery" empty="No attempts" /></td>
      </tr>)}</tbody>
    </table>
  </figure>
}

export function CountChart({ values, title }: { values: Array<{ name: string; value: number }>; title: string }) {
  if (!values.some(item => item.value > 0)) return <Empty text="No events recorded." />
  return <><div className="chart short" role="img" aria-label={title}>
    <ResponsiveContainer width="100%" height="100%" minWidth={0}>
      <BarChart data={values} layout="vertical" margin={{ left: 12, top: 8, right: 18, bottom: 4 }}>
        <XAxis type="number" allowDecimals={false} hide />
        <YAxis dataKey="name" type="category" width={122} tick={{ fill: 'var(--muted)', fontSize: 11 }} axisLine={false} tickLine={false} />
        <Tooltip cursor={{ fill: 'var(--hover)' }} contentStyle={{ background: 'var(--panel)', borderColor: 'var(--line)' }} />
        <Bar dataKey="value" name="Count" fill="var(--accent)" radius={[0, 3, 3, 0]} maxBarSize={12} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  </div><details className="chart-alternative"><summary>View chart data</summary>
    <Table columns={['Name', 'Count']} rows={values.map(item => [item.name, count(item.value)])} /></details></>
}
