// Full-page screenshots of the core screens at 1280x720 for a design review.
// Needs checks/serve_rollback.py running. Usage: node screenshots.mjs <out-dir>
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'

const BASE = 'http://127.0.0.1:8001'
const OUT = process.argv[2] ?? 'shots'
const RUN = 'RUN-BASE-v1-20261106T120940Z-0e70ee'
const RUN2 = 'RUN-BASE-v1-20261105T114909Z-10c5e2'
const PAGES = [
  ['01-home', '/app/'],
  ['02-datasets', '/app/datasets'],
  ['03-dataset', '/app/datasets/BASE'],
  ['04-table', '/app/datasets/BASE/supply_contracts?q=Clearwater'],
  ['05-record', '/app/datasets/BASE/supply_contracts/record?key=CTR-00066'],
  ['06-policies', '/app/policies'],
  ['07-incoterms', '/app/incoterms'],
  ['08-graph', '/app/graph'],
  ['09-runs', '/app/runs'],
  ['10-run', `/app/runs/${RUN}`],
  ['11-results', `/app/runs/${RUN}/results`],
  ['12-compare', `/app/compare?base=${RUN}&compare=${RUN2}`],
  ['13-decision', `/app/decision?run=${RUN2}&baseline=${RUN}`],
]
mkdirSync(OUT, { recursive: true })
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const page = await (await browser.newContext({ viewport: { width: 1280, height: 720 } })).newPage()
await page.request.post(BASE + '/api/session', { data: { actor_id: 'checker', password: 'checker-password-123' } })
for (const [name, path] of process.argv[3] ? PAGES.filter(([n]) => process.argv.slice(3).some((a) => n.startsWith(a))) : PAGES) {
  await page.goto(BASE + path, { waitUntil: 'networkidle' })
  await page.waitForFunction(() => !document.querySelector('.loading'), null, { timeout: 15000 }).catch(() => {})
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: false })
  await page.screenshot({ path: `${OUT}/${name}-full.png`, fullPage: true })
  console.log(name)
}
await browser.close()
