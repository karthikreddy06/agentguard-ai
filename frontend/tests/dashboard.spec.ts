import { expect, test } from '@playwright/test'

const routes = [
  ['/', 'Overview'], ['/models', 'Models'], ['/traces', 'Execution traces'], ['/failures', 'Failures'],
  ['/cost', 'Cost & quota'], ['/routing', 'Adaptive routing'], ['/evaluations', 'Evaluations'],
  ['/policies', 'Policy comparison'], ['/playground', 'Playground'],
]

test('all modules render at desktop, tablet and mobile widths', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  for (const [width, height] of [[1440, 1000], [820, 1000], [390, 844]]) {
    await page.setViewportSize({ width, height })
    for (const [path, title] of routes) {
      await page.goto(path)
      await expect(page.getByRole('heading', { level: 1, name: title, exact: true })).toBeVisible()
      await expect(page.getByLabel('Loading data')).toHaveCount(0)
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1)
    }
  }
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.getByRole('navigation', { name: 'Dashboard navigation' }).getByRole('link', { name: 'Models' }).click()
  await expect(page.getByRole('heading', { name: 'Models', level: 1 })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Open navigation' })).toHaveAttribute('aria-expanded', 'false')
  expect(errors).toEqual([])
})

test('overview chart and cards match the real analytics data; theme persists', async ({ page, request }) => {
  const stats = await (await request.get('/v1/analytics/overview')).json()
  const trend = await (await request.get('/v1/dashboard/trend')).json()
  await page.goto('/')
  await expect(page.getByTestId('activity-chart')).toBeVisible()
  const paths = await page.getByTestId('activity-chart').locator('.recharts-area-curve').evaluateAll(
    curves => curves.map(curve => curve.getAttribute('d') ?? ''),
  )
  expect(paths).toHaveLength(2)
  expect(paths.every(path => path.includes('L') && !path.includes('C'))).toBe(true)
  const requestCard = page.locator('.metric').filter({ hasText: 'Inference requests' })
  await expect(requestCard.locator('strong')).toHaveText(new Intl.NumberFormat('en-IN').format(stats.traces))
  await page.locator('summary').filter({ hasText: 'View chart data' }).first().click()
  const chart = page.getByRole('region', { name: 'Request activity' })
  const rows = chart.count().then(async n => n ? await chart.locator('tbody tr').count() : await page.locator('details[open] tbody tr').count())
  expect(await rows).toBe(trend.days.length)
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  await expect(page.locator('.shell')).toHaveClass(/compact-nav/)
  await page.getByRole('button', { name: 'Expand sidebar' }).click()
})

test('trace filters, pagination and interactive routing details', async ({ page, request }) => {
  await page.goto('/traces')
  await expect(page.getByRole('button', { name: 'Next page' })).toBeEnabled()
  const first = await page.getByRole('table').getByRole('link').first().innerText()
  await page.getByRole('button', { name: 'Next page' }).click()
  await expect(page.getByText(/^16–\d+ of /)).toBeVisible()
  await page.getByRole('textbox', { name: 'Trace ID', exact: true }).fill(first)
  await page.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(page.getByText(/1–1 of 1/)).toBeVisible()
  await page.getByRole('table').getByRole('link', { name: first }).click()
  await expect(page.getByRole('heading', { name: 'Execution timeline' })).toBeVisible()
  const history = await (await request.get('/v1/routing/history')).json()
  const routed = history.find((row: { decisions: unknown[] }) => row.decisions.length >= 2)
  expect(routed).toBeTruthy()
  await page.goto(`/routing/${routed.id}`)
  const decision = page.locator('.flow-step').nth(1)
  await decision.click()
  await expect(decision).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText('Selection reason')).toBeVisible()
})

test('replay evidence stays distinct and paired comparisons are visible', async ({ page }) => {
  await page.goto('/policies')
  await expect(page.getByText(/Adaptive routing and fixed fallback tied/)).toBeVisible()
  await page.getByLabel('Cohort').selectOption('held_out/fault')
  await expect(page.getByText(/successful tasks in this Held out cohort/)).toBeVisible()
  await expect(page.getByText('95% interval')).toBeVisible()
  await page.getByLabel('Evidence source').selectOption('historical')
  const historical = page.getByRole('figure', { name: 'Measured policy outcome rates' })
  await expect(historical.getByRole('row').filter({ hasText: 'Failure-aware adaptive' })).toContainText('3/3')
  await page.getByLabel('Evidence source').selectOption('operational')
  await expect(page.getByRole('heading', { name: 'Operational routing outcomes' })).toBeVisible()
  await expect(page.getByText(/Adaptive routing and fixed fallback tied/)).toHaveCount(0)
})

test('routing summary follows the policy filter and shows recovery sample sizes', async ({ page, request }) => {
  const history = await (await request.get('/v1/routing/history')).json() as import('../src/api').Route[]
  const selected = history.filter(row => row.policy === 'failure-aware-adaptive')
  const attempts = selected.flatMap(row => row.attempts.filter(attempt => attempt.action !== 'initial'))
  await page.goto('/routing')
  const summary = page.getByRole('region', { name: 'Routing summary' })
  await expect(summary.getByText('Routed executions', { exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Policy', exact: true }).selectOption('failure-aware-adaptive')
  await expect(summary.locator('.metric').filter({ has: page.getByText('Routed executions', { exact: true }) }).locator('strong'))
    .toHaveText(String(selected.length))
  await expect(summary.locator('.metric').filter({ hasText: 'Recovery success' }))
    .toContainText(`${attempts.filter(attempt => !attempt.failure).length}/${attempts.length} valid attempts`)
  await expect(page.getByRole('table').locator('tbody tr')).toHaveCount(selected.length)
})

test('policy chart reads the selected evidence and separates missing from measured zero', async ({ page, request }) => {
  const replay = await (await request.get('/v1/analytics/experiments?mode=replay&limit=1')).json()
  const experiment = await (await request.get(`/v1/analytics/experiments/${replay.items[0].id}?limit=1`)).json()
  const measurements = experiment.run_summary['development/fault'].policies['failure-aware-adaptive']
  await page.goto('/policies')
  const chart = page.getByRole('figure', { name: 'Measured policy outcome rates' })
  const adaptive = chart.getByRole('row').filter({ hasText: 'Failure-aware adaptive' })
  await expect(adaptive.locator('.rate-outcome')).toContainText(`${measurements.passed}/${measurements.tasks}`)
  await expect(adaptive.locator('.rate-recovery')).toContainText(`${measurements.recoveries.runtime_valid}/${measurements.recoveries.attempted}`)
  await expect(chart.getByRole('row').filter({ hasText: 'Always GPT-OSS 20B' }).locator('.rate-outcome')).toHaveText('Unmeasured')
  await page.getByLabel('Evidence source').selectOption('live_local')
  await page.getByLabel('Cohort').selectOption('held_out/fault')
  await expect(adaptive.locator('.rate-outcome')).toHaveAttribute('data-state', 'measured')
  await expect(adaptive.locator('.rate-outcome')).toHaveText('0% · 0/2')
  await expect(adaptive.locator('.rate-recovery')).toHaveText('0% · 0/2')
})

test('mobile trace tables retain every column and keep the trace ID in view', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/traces')
  const table = page.getByRole('region', { name: 'Trace ID table scroll area' })
  const first = table.getByRole('columnheader', { name: 'Trace ID', exact: true })
  const leadingColumn = await first.boundingBox()
  expect(leadingColumn?.width).toBeGreaterThanOrEqual(88)
  const forward = page.getByRole('button', { name: 'Scroll table right' })
  const back = page.getByRole('button', { name: 'Scroll table left' })
  await expect(back).toBeDisabled()
  await forward.click()
  await expect(back).toBeEnabled()
  expect((await first.boundingBox())?.x).toBeCloseTo(leadingColumn!.x, 0)
  await table.evaluate(el => { el.scrollLeft = el.scrollWidth })
  await expect(forward).toBeDisabled()
  await expect(table.getByRole('columnheader', { name: 'Outcome', exact: true })).toBeInViewport()
})

test('playground guards cloud actions and executes simulated and live local requests', async ({ page, request }) => {
  await page.goto('/playground')
  await page.getByRole('combobox', { name: 'Model', exact: true }).selectOption('openai/gpt-oss-20b')
  await expect(page.getByRole('button', { name: 'Execute request' })).toBeDisabled()
  const denied = await request.post('/v1/dashboard/playground', { data: {
    mode: 'manual', request: { model: 'openai/gpt-oss-20b', messages: [{ role: 'user', content: 'READY' }] },
  } })
  expect(denied.status()).toBe(403)
  await page.getByLabel('Execution mode').selectOption('simulated')
  await page.getByLabel('Fault injection').selectOption('missing_argument')
  await page.getByRole('button', { name: 'Run simulation' }).click()
  await expect(page.getByText('0 live calls')).toBeVisible()
  await expect(page.getByLabel('Simulated state')).toContainText('confirmed')
  await expect(page.getByRole('button', { name: /Same model repair/ })).toBeVisible()
  await page.getByLabel('Execution mode').selectOption('manual')
  await page.getByRole('combobox', { name: 'Model', exact: true }).selectOption('llama3.2:1b')
  await page.getByLabel('Prompt').fill('Reply with READY.')
  await page.getByRole('button', { name: 'Execute request' }).click()
  await expect(page.getByRole('link', { name: 'Inspect trace' })).toBeVisible({ timeout: 20000 })
  await expect(page.getByLabel('Model response')).toContainText(/ready/i)
  await page.getByRole('combobox', { name: 'Execution mode' }).selectOption('adaptive')
  await page.getByRole('combobox', { name: 'Routing policy' }).selectOption('always-local')
  await page.getByRole('combobox', { name: 'Output format' }).selectOption('json')
  await page.getByLabel('Prompt').fill('Return only this object: {"status":"READY"}.')
  await page.getByRole('button', { name: 'Execute request' }).click()
  await expect(page.getByRole('link', { name: 'Open saved routing execution' })).toBeVisible({ timeout: 20000 })
  await expect(page.getByLabel('Model response')).toContainText('"status": "READY"')
})

test('evaluation preflight, bounded run, task filters and exports', async ({ page }) => {
  await page.goto('/evaluations')
  await expect(page.getByRole('button', { name: 'Start evaluation' })).toBeDisabled()
  await page.getByLabel('Fault scenario').selectOption('provider_timeout')
  await page.getByRole('button', { name: 'Plan run' }).click()
  await expect(page.getByText(/6 cases · up to 7 attempts/)).toBeVisible()
  await page.getByRole('button', { name: 'Start evaluation' }).click()
  await expect(page.getByText('6 / 6 cases')).toBeVisible({ timeout: 15000 })
  await page.getByRole('combobox', { name: 'Scenario', exact: true }).selectOption('injected')
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'CSV' }).click()
  expect((await download).suggestedFilename()).toMatch(/\.csv$/)
  const json = page.waitForEvent('download')
  await page.getByRole('button', { name: 'JSON' }).click()
  expect((await json).suggestedFilename()).toMatch(/\.json$/)
  await page.getByLabel('Dataset split').selectOption('held_out')
  await expect(page.getByText('No records match these filters.')).toBeVisible()
})

test('loading, empty and error states have recoverable actions', async ({ page }) => {
  let pending: (() => void) | undefined
  const hold = new Promise<void>(resolve => { pending = resolve })
  await page.route('**/v1/dashboard/traces?**', async route => {
    await hold
    await route.fulfill({ status: 503, json: { detail: 'Test backend unavailable.' } })
  })
  await page.goto('/traces')
  await expect(page.getByLabel('Loading data')).toBeVisible()
  pending?.()
  await expect(page.getByRole('alert')).toContainText('Test backend unavailable.')
  await page.unroute('**/v1/dashboard/traces?**')
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.getByRole('table')).toBeVisible()
  await page.getByRole('textbox', { name: 'Trace ID', exact: true }).fill('no-match-for-this-uuid')
  await page.getByRole('button', { name: 'Search' }).click()
  await expect(page.getByText('No records match these filters.')).toBeVisible()
})
