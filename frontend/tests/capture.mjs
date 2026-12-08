import { chromium } from '@playwright/test'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { performance } from 'node:perf_hooks'

const baseURL = process.env.AGENTGUARD_BROWSER_URL || 'http://127.0.0.1:5173'
const output = resolve(process.env.AGENTGUARD_SCREENSHOTS || '../reports/phase5-screenshots')
const metricsPath = process.env.AGENTGUARD_BROWSER_PROFILE
  ? resolve(process.env.AGENTGUARD_BROWSER_PROFILE)
  : resolve(output, '../phase5-browser-profile.json')
const browser = await chromium.launch({ channel: 'chrome' })
const context = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 })
const page = await context.newPage()
const cdp = await context.newCDPSession(page)
const reports = []
const errors = []
page.on('pageerror', error => errors.push(error.message))
await cdp.send('Performance.enable')
await mkdir(output, { recursive: true })

async function capture(path, name, before) {
  const started = performance.now()
  await page.goto(path, { waitUntil: 'domcontentloaded' })
  await page.locator('h1').waitFor()
  await page.getByLabel('Loading data').first().waitFor({ state: 'hidden' })
  const elapsed = performance.now() - started
  if (before) await before()
  await page.screenshot({ path: resolve(output, name + '.png'), fullPage: true, animations: 'disabled' })
  const values = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map(metric => [metric.name, metric.value]))
  const detail = await page.evaluate(() => ({
    viewport: [window.innerWidth, window.innerHeight],
    nav_ms: performance.getEntriesByType('navigation')[0]?.domContentLoadedEventEnd,
    transferred_bytes: performance.getEntriesByType('resource').reduce((sum, entry) => sum + entry.transferSize, 0),
    full_width: document.documentElement.scrollWidth,
  }))
  reports.push({ path, screenshot: name + '.png', ready_ms: Number(elapsed.toFixed(1)), heap_used_bytes: values.JSHeapUsedSize, ...detail })
}

try {
  for (const [path, name] of [
    ['/', '01-overview'], ['/models', '02-models'], ['/routing', '03-routing'],
    ['/evaluations', '04-evaluations'], ['/failures', '05-failures'], ['/policies', '06-policy-comparison'],
    ['/traces', '07-traces'], ['/playground', '08-playground'], ['/cost', '09-cost-and-quota'],
  ]) await capture(path, name, path === '/playground' ? async () => {
    await page.getByRole('combobox', { name: 'Execution mode' }).selectOption('simulated')
    await page.getByRole('combobox', { name: 'Fault injection' }).selectOption('missing_argument')
    await page.getByRole('button', { name: 'Run simulation' }).click()
    await page.getByText('0 live calls').waitFor()
  } : path === '/evaluations' ? async () => {
    const runs = await (await context.request.get('/v1/dashboard/evaluation-runs?limit=10')).json()
    const run = runs.items.find(item => item.config.fault?.kind === 'provider_timeout' && item.state === 'completed')
    if (run) {
      await page.getByRole('combobox', { name: 'Evaluation run' }).selectOption(run.id)
      await page.getByRole('button', { name: 'CSV' }).waitFor()
    }
  } : undefined)
  const history = await (await context.request.get('/v1/routing/history')).json()
  const route = history.find(row => row.decisions.length > 1 && row.policy === 'failure-aware-adaptive')
  if (route) await capture('/routing/' + route.id, '10-routing-flow', async () => page.locator('.flow-step').nth(1).click())
  const trace = (await (await context.request.get('/v1/dashboard/traces?limit=1')).json()).items[0]?.trace
  if (trace) await capture('/traces/' + trace.trace_id, '11-trace-timeline')
  await page.setViewportSize({ width: 820, height: 1000 })
  await capture('/models', '12-tablet-models')
  await page.setViewportSize({ width: 390, height: 844 })
  await capture('/', '13-mobile-overview')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await capture('/', '14-light-overview', async () => {
    await page.getByRole('button', { name: 'Switch to light theme' }).click()
    await page.locator('html[data-theme="light"]').waitFor()
  })
  await writeFile(metricsPath, JSON.stringify({ browser: browser.version(), captured_at: new Date().toISOString(), pages: reports, errors }, null, 2) + '\n')
  if (errors.length) throw new Error(errors.join('\n'))
  console.log(`Captured ${reports.length} screenshots and browser timing/heap metrics.`)
} finally {
  await browser.close()
}
