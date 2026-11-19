// Accessibility (CAP-N-004) and browser/viewport (CAP-N-010) check of the core journeys, in the
// installed Google Chrome at 1280x720, against the rolled-back app on :8001.
// For each page: axe-core WCAG 2.0/2.1/2.2 A+AA rules, horizontal scrolling, load time.
// Plus a keyboard-only sign-in. Writes results.json next to this file.
import { chromium } from 'playwright-core'
import { readFileSync, writeFileSync } from 'node:fs'

const BASE = 'http://127.0.0.1:8001'
const AXE = readFileSync(new URL('./node_modules/axe-core/axe.min.js', import.meta.url), 'utf8')
const RUN = 'RUN-BASE-v1-20261106T120940Z-0e70ee'
const RUN2 = 'RUN-BASE-v1-20261105T114909Z-10c5e2'
const PAGES = [
  ['Start here (home)', '/app/'],
  ['Datasets', '/app/datasets'],
  ['One dataset (draft, publish, versions)', '/app/datasets/BASE'],
  ['A table', '/app/datasets/BASE/supply_contracts?q=Clearwater'],
  ['A record and its history', '/app/datasets/BASE/supply_contracts/record?key=CTR-00066'],
  ['Add a record (copy)', '/app/datasets/BASE/shipping_lanes/new?from=LANE-00072'],
  ['Policies', '/app/policies'],
  ['Incoterms', '/app/incoterms'],
  ['One Incoterm', '/app/incoterms/BASE/FCA'],
  ['Supply graph', '/app/graph'],
  ['Solve runs', '/app/runs'],
  ['One run', `/app/runs/${RUN}`],
  ['Results', `/app/runs/${RUN}/results`],
  ['Compare', `/app/compare?base=${RUN}&compare=${RUN2}`],
  ['Decision summary', `/app/decision?run=${RUN2}&baseline=${RUN}`],
  ['Glossary', '/app/glossary'],
]

const browser = await chromium.launch({ channel: 'chrome', headless: true })
const context = await browser.newContext({ viewport: { width: 1280, height: 720 } })
const page = await context.newPage()
const out = { browser: `Google Chrome ${browser.version()}`, viewport: '1280x720', when: new Date().toISOString(), pages: [] }

async function audit(name, path) {
  const t0 = Date.now()
  await page.goto(BASE + path, { waitUntil: 'networkidle' })
  await page.waitForFunction(() => !document.querySelector('.loading'), null, { timeout: 15000 }).catch(() => {})
  const ms = Date.now() - t0
  await page.addScriptTag({ content: AXE })
  const axe = await page.evaluate(async () => {
    // eslint-disable-next-line no-undef
    const r = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] } })
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, count: v.nodes.length,
      examples: v.nodes.slice(0, 3).map((n) => n.target.join(' ')) }))
  })
  const layout = await page.evaluate(() => ({
    horizontalScroll: document.documentElement.scrollWidth > document.documentElement.clientWidth,
    width: document.documentElement.scrollWidth,
    h1: document.querySelector('h1')?.textContent?.trim() ?? null,
    error: document.querySelector('.banner.error')?.textContent?.trim() ?? null,
  }))
  out.pages.push({ name, path, loadMs: ms, ...layout, violations: axe })
  console.log(`${axe.length ? '✗' : '✓'} ${name.padEnd(40)} ${String(ms).padStart(5)} ms  scroll:${layout.horizontalScroll ? 'YES' : 'no'}  ${axe.map((v) => `${v.id}(${v.count})`).join(' ')}${layout.error ? '  ERROR: ' + layout.error : ''}`)
}

// Keyboard-only sign-in: Tab to each field, type, Enter submits
await page.goto(BASE + '/app/login', { waitUntil: 'networkidle' })
await audit('Sign in', '/app/login')
const focusOrder = []
for (let i = 0; i < 6; i++) {
  await page.keyboard.press('Tab')
  focusOrder.push(await page.evaluate(() => {
    const el = document.activeElement
    const style = getComputedStyle(el)
    return { tag: el.tagName, label: el.labels?.[0]?.textContent?.trim() ?? el.textContent?.trim()?.slice(0, 30) ?? '',
             outline: style.outlineStyle !== 'none' && style.outlineWidth !== '0px' }
  }))
}
await page.goto(BASE + '/app/login', { waitUntil: 'networkidle' })
await page.keyboard.press('Tab')                     // skip link
await page.keyboard.press('Tab')                     // CAP-001 link
await page.keyboard.press('Tab')
await page.keyboard.type('checker')
await page.keyboard.press('Tab')
await page.keyboard.type('checker-password-123')
await page.keyboard.press('Enter')
await page.waitForURL((u) => !u.pathname.endsWith('/login'), { timeout: 10000 }).catch(() => {})
const signedIn = !page.url().endsWith('/login')
out.keyboard = { focusOrder, signedInWithKeyboardOnly: signedIn }
console.log('keyboard sign-in:', signedIn ? 'ok' : 'FAILED', JSON.stringify(focusOrder))
if (!signedIn) {      // fall back so the rest can still be checked
  await page.request.post(BASE + '/api/session', { data: { actor_id: 'checker', password: 'checker-password-123' } })
}

for (const [name, path] of PAGES) await audit(name, path)
writeFileSync(new URL('../capstone/docs/evidence/accessibility.json', import.meta.url), JSON.stringify(out, null, 2))
await browser.close()
