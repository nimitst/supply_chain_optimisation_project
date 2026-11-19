import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { query } from '../api'
import { ErrorBanner, ExportTable, RunTag } from '../components'
import { money } from '../format'
import { useApi } from '../hooks'
import { runName } from '../plain'
import type { RunDetail as RunDetailData } from '../types'

// Results of one run (CAP-F-021..F-023), in three tabs:
//   plan         what is ordered, shipped, made, held and served, week by week
//   constraints  what limits the plan, and demand at risk
//   trace        where a pool's value comes from, followed step by step back to external sources
// The tab and the traced pool are in the URL, so the browser's back button steps back up a trace.

type Row = Record<string, string | number | boolean | null>
interface Plan { periods: string[]; weekly: Row[]; orders: Row[]; shipments: Row[]; production: Row[]; inventory: Row[]; service: Row[] }
interface Family { family: string; name: string; meaning: string; rows: number; at_limit: number; violations: number; hard: boolean }
interface Limit { family: string; name: string; label: string; week: string; used?: number; limit?: number; use: number }
interface Constraints {
  families: Family[]; bottlenecks: Limit[]; busiest: Limit[]; near: number
  moq_at_limit: { label: string; week: string; value: number; limit: number }[]
  hard_safety_stock_at_floor: { label: string; week: string; value: number; limit: number }[]
  soft_shortfalls: { entity: string; label: string; weeks: number; worst_gap: number; first_week: string }[]
  plant_buffers_short: { label: string; weeks: number; worst_gap: number; first_week: string }[]
  gates: { approvals_not_approved: { approval: string; status: string; label: string }[]; contracts_inactive: string[];
           contracts_on_inactive_incoterm: string[]; approval_caps_near_limit: Limit[] }
  demand_at_risk: { plant: string; material: string; week: string; demand: number; short: number }[]
  duals: string
}
interface PoolKey { node: string; material: string; period: string }
interface Part {
  kind: 'OPENING_BOOK' | 'CARRIED' | 'RECEIPT' | 'PURCHASE' | 'PRODUCTION'; label: string; quantity: number; value: number
  share: number; link: PoolKey | null; link_value?: number; added: { component: string; value: number }[]
  inputs?: { material: string; quantity: number; value: number; link: PoolKey }[]
}
interface Trace {
  node: string; site: string; material: string; material_label: string; period: string; pool_quantity: number
  pool_value_eur: number; unit_cost_eur: number; closing_value_eur: number
  uses: { shipped: number; consumed: number; served: number; closing: number }; parts: Part[]; residual_eur: number
  lineage: { type: string; entity: string; component: string; value: number; share: number }[]
}
interface Starts { served: (PoolKey & { label: string; value: number })[]; closing: (PoolKey & { label: string; value: number })[]; periods: string[] }

const enc = encodeURIComponent
const n1 = (v: unknown) => typeof v === 'number' ? v.toLocaleString('en-GB', { maximumFractionDigits: 2 }) : String(v ?? '—')
const pct = (v: number) => `${(v * 100).toFixed(1)}%`

export default function Results() {
  const runId = useParams().runId ?? ''
  const [params] = useSearchParams()
  const tab = params.get('tab') ?? 'plan'
  const run = useApi<RunDetailData>(`/runs/${enc(runId)}`).data?.run
  const base = `/runs/${enc(runId)}/results`
  return (
    <>
      <p><Link to="/runs">Solve runs</Link> › <Link to={`/runs/${enc(runId)}`}>{run ? runName(run) : runId}</Link> › plan</p>
      <h1>The plan{run && <>: {run.dataset_version_id} with {run.policy_configuration_id}</>}</h1>
      {run && <p><RunTag label={run.label} /><span className="subtle-id">Run {runId}</span></p>}
      <nav className="tabs" aria-label="Results">
        {([['plan', 'Plan by week'], ['constraints', 'Constraints and risk'], ['trace', 'Value trace']] as const).map(([k, label]) => (
          <Link key={k} to={`${base}?tab=${k}`} className={tab === k ? 'active' : undefined}
                aria-current={tab === k ? 'page' : undefined}>{label}</Link>
        ))}
      </nav>
      {tab === 'plan' && <PlanTab runId={runId} />}
      {tab === 'constraints' && <ConstraintsTab runId={runId} />}
      {tab === 'trace' && <TraceTab runId={runId} />}
    </>
  )
}

// =============================================================================
// Plan by week (F-021)
// =============================================================================
const TABLES: Record<string, { title: string; note: string; cols: [string, string][] }> = {
  orders: { title: 'Sourcing and orders', note: 'Orders placed on supply contracts in their dispatch week, and purchases from boundary sources.',
    cols: [['week', 'Week'], ['contract', 'Contract'], ['seller', 'From'], ['buyer', 'To'], ['material', 'Material'],
      ['lots', 'Lots'], ['quantity', 'Quantity'], ['unit_price', 'Unit price'], ['fixed_order_eur', 'Fixed order cost (EUR)']] },
  shipments: { title: 'Shipments', note: 'Each shipment from dispatch to arrival; added cost is freight, duty, insurance and fixed shipment cost.',
    cols: [['week', 'Dispatched'], ['arrives', 'Arrives'], ['from', 'From'], ['to', 'To'], ['mode', 'Mode'], ['material', 'Material'],
      ['quantity', 'Quantity'], ['dispatched_value_eur', 'Value sent (EUR)'], ['added_cost_eur', 'Added cost (EUR)'], ['receipt_value_eur', 'Value received (EUR)']] },
  production: { title: 'Transformations', note: 'Production runs: inputs consumed, output made, and conversion, setup, overhead and markup added.',
    cols: [['week', 'Week'], ['site', 'Site'], ['recipe', 'Recipe'], ['makes', 'Makes'], ['input', 'Input qty'], ['output', 'Output qty'],
      ['surge', 'Surge qty'], ['input_value_eur', 'Input value (EUR)'], ['added_cost_eur', 'Added cost (EUR)'], ['output_value_eur', 'Output value (EUR)']] },
  inventory: { title: 'Inventory', note: 'Each stock pool per week: opening + received + produced = shipped + consumed + served + closing.',
    cols: [['week', 'Week'], ['site', 'Site'], ['material', 'Material'], ['opening', 'Opening'], ['received', 'Received'], ['produced', 'Produced'],
      ['shipped', 'Shipped'], ['consumed', 'Consumed'], ['served', 'Served'], ['closing', 'Closing'], ['unit_cost_eur', 'Unit cost (EUR)'],
      ['closing_value_eur', 'Closing value (EUR)']] },
  service: { title: 'Service', note: 'Demand at each plant per week and how much of it was served.',
    cols: [['week', 'Week'], ['plant', 'Plant'], ['material', 'Material'], ['demand', 'Demand'], ['served', 'Served'], ['short', 'Short'],
      ['unit_cost_eur', 'Unit cost (EUR)'], ['served_value_eur', 'Served value (EUR)']] },
}
const NUMERIC = new Set(['lots', 'quantity', 'unit_price', 'fixed_order_eur', 'dispatched_value_eur', 'added_cost_eur', 'receipt_value_eur',
  'input', 'output', 'surge', 'input_value_eur', 'output_value_eur', 'opening', 'received', 'produced', 'shipped', 'consumed', 'served',
  'closing', 'unit_cost_eur', 'closing_value_eur', 'demand', 'short', 'served_value_eur'])

function PlanTab({ runId }: { runId: string }) {
  const { data, error } = useApi<Plan>(`/runs/${enc(runId)}/results/plan`)
  const [table, setTable] = useState('shipments')
  const [week, setWeek] = useState('')
  const [text, setText] = useState('')
  if (!data) return error ? <ErrorBanner message={error} /> : <p className="loading">Loading the plan…</p>
  const def = TABLES[table]
  const needle = text.toLowerCase()
  const rows = (data[table as keyof Plan] as Row[]).filter((r) => (!week || r.week === week)
    && (!needle || Object.values(r).some((v) => String(v ?? '').toLowerCase().includes(needle))))
  const traceable = table === 'inventory' || table === 'service'

  return (
    <>
      <h2>Week by week</h2>
      <ExportTable filename={`${runId}_weekly`}>
        <table>
          <thead><tr><th scope="col">Week</th><th scope="col" className="num">Demand</th><th scope="col" className="num">Served</th>
            <th scope="col" className="num">Short</th><th scope="col" className="num">Ordered</th><th scope="col" className="num">Shipped</th>
            <th scope="col" className="num">Received</th><th scope="col" className="num">Produced</th><th scope="col" className="num">Stock at week end</th>
            <th scope="col" className="num">Stock value (EUR)</th><th scope="col" className="num">Cost added (EUR)</th></tr></thead>
          <tbody>{data.weekly.map((w) => (
            <tr key={String(w.period)}><th scope="row"><button type="button" className="linklike" onClick={() => setWeek(String(w.period))}>{w.period}</button></th>
              {['demand', 'served', 'short', 'ordered', 'shipped', 'received', 'produced', 'closing_stock'].map((k) =>
                <td key={k} className="num">{n1(w[k])}</td>)}
              <td className="num">{money(w.closing_value_eur as number)}</td><td className="num">{money(w.cost_eur as number)}</td></tr>
          ))}</tbody>
        </table>
      </ExportTable>
      <p className="note">Quantities in units. Cost added is every ledger entry in that week (capitalised and not). Select a week to filter the detail below.</p>

      <h2>Detail</h2>
      <div className="graph-controls">
        <div>
          <label htmlFor="table">Show</label>
          <select id="table" value={table} onChange={(e) => setTable(e.target.value)}>
            {Object.entries(TABLES).map(([k, t]) => <option key={k} value={k}>{t.title}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="week">Week</label>
          <select id="week" value={week} onChange={(e) => setWeek(e.target.value)}>
            <option value="">All 12 weeks</option>
            {data.periods.map((p) => <option key={p}>{p}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="text">Filter (site, material, contract…)</label>
          <input id="text" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. Dortmund, MAT-0029" />
        </div>
      </div>
      <p className="note">{def.note} {rows.length} row{rows.length !== 1 && 's'}.</p>
      <ExportTable filename={`${runId}_${table}${week ? `_${week}` : ''}`}>
        <table>
          <thead><tr>{def.cols.map(([k, label]) => <th key={k} scope="col" className={NUMERIC.has(k) ? 'num' : undefined}>{label}</th>)}
            {traceable && <th scope="col">Value</th>}</tr></thead>
          <tbody>{rows.slice(0, 500).map((r, i) => (
            <tr key={i}>{def.cols.map(([k]) => <td key={k} className={NUMERIC.has(k) ? 'num' : undefined}>
              {r[k] === null ? '—' : NUMERIC.has(k) ? n1(r[k]) : String(r[k])}</td>)}
              {traceable && <td><Link to={`?${new URLSearchParams({ tab: 'trace', node: String(r.node), material: String(r.material_id), period: String(r.week) })}`}>trace</Link></td>}
            </tr>
          ))}</tbody>
        </table>
      </ExportTable>
      {rows.length > 500 && <p className="note">Showing the first 500; narrow the filter, or download to get every row.</p>}
    </>
  )
}

// =============================================================================
// Constraints and risk (F-022)
// =============================================================================
function ConstraintsTab({ runId }: { runId: string }) {
  const { data: c, error } = useApi<Constraints>(`/runs/${enc(runId)}/results/constraints`)
  if (!c) return error ? <ErrorBanner message={error} /> : <p className="loading">Reading the constraints…</p>
  const g = c.gates
  const caps = c.bottlenecks.filter((b) => b.family !== 'APPROVAL_SHARE')

  return (
    <>
      <h2>What this means for the recommendation</h2>
      <ul className="findings">
        <li>{c.demand_at_risk.length === 0
          ? <><strong>No demand at risk:</strong> every plant is served in full in every week.</>
          : <><strong>{c.demand_at_risk.length} demand rows short:</strong> see "Demand at risk" below. Service is protected first, so these could not be served by any plan.</>}</li>
        <li><strong>{g.approval_caps_near_limit.length} approval share cap{g.approval_caps_near_limit.length !== 1 && 's'}</strong> at
          {' '}{pct(c.near)} or more of their limit. These are the approval gates that shape sourcing: the plan would buy more from these
          sources if the approvals allowed it, so widening an approval is the change most likely to move the plan.</li>
        <li><strong>{caps.length} physical capacit{caps.length !== 1 ? 'ies' : 'y'}</strong> (lanes, storage, production, sources) at {pct(c.near)} or
          more in some week{caps.length === 0 && '. Capacity is not what limits this plan'}.</li>
        <li><strong>{c.moq_at_limit.length} order{c.moq_at_limit.length !== 1 && 's'}</strong> placed at exactly the minimum order quantity: there the
          MOQ, not need, sets the lot, which leaves extra stock.</li>
        <li><strong>{c.soft_shortfalls.length} SOFT safety-stock buffers</strong> fall below target in some week
          ({c.plant_buffers_short.length} at plants). The default policy reports them but doesn't enforce them; a resilience policy can.</li>
      </ul>
      <p className="note">Dual values are {c.duals}.</p>

      <Section title={`At or near the limit (≥ ${pct(c.near)} used)`} empty="Nothing is used at that level."
               rows={c.bottlenecks} file={`${runId}_bottlenecks`}
               head={['Constraint', 'What', 'Week', 'Used', 'Limit', 'Use']}
               row={(b) => [b.name, b.label, b.week, n1(b.used), n1(b.limit), pct(b.use)]} />

      <h2>Busiest of each kind</h2>
      <ExportTable filename={`${runId}_busiest`}>
        <table>
          <thead><tr><th scope="col">Constraint</th><th scope="col">Busiest</th><th scope="col">Week</th><th scope="col" className="num">Use</th></tr></thead>
          <tbody>{c.busiest.map((b) => (
            <tr key={b.family}><th scope="row">{b.name}</th><td>{b.label}</td><td>{b.week}</td>
              <td className="num"><span className="bar" style={{ width: `${Math.min(100, b.use * 100)}%` }} aria-hidden="true" />{pct(b.use)}</td></tr>
          ))}</tbody>
        </table>
      </ExportTable>

      <Section title="Demand at risk" empty="None: all demand is served." rows={c.demand_at_risk} file={`${runId}_demand_at_risk`}
               head={['Plant', 'Material', 'Week', 'Demand', 'Short']} row={(d) => [d.plant, d.material, d.week, n1(d.demand), n1(d.short)]} />

      <h2>Approval gates in the data</h2>
      <ul>
        <li>Approvals not APPROVED (can't be used): {g.approvals_not_approved.length === 0 ? 'none'
          : g.approvals_not_approved.map((a) => `${a.approval} ${a.status} (${a.label})`).join('; ')}</li>
        <li>Inactive contracts: {g.contracts_inactive.join(', ') || 'none'}</li>
        <li>Contracts on an inactive Incoterm: {g.contracts_on_inactive_incoterm.join(', ') || 'none'} <Link to="/incoterms">Incoterms</Link></li>
      </ul>

      <Section title="SOFT safety stock below target" empty="Every SOFT buffer is met." rows={c.soft_shortfalls} file={`${runId}_soft_buffers`}
               head={['Pool', 'Weeks below', 'Largest gap', 'First week']} row={(s) => [s.label, s.weeks, n1(s.worst_gap), s.first_week]} />
      <Section title="Orders at exactly the minimum order quantity" empty="None." rows={c.moq_at_limit} file={`${runId}_moq`}
               head={['Order', 'Week', 'Ordered', 'MOQ']} row={(m) => [m.label, m.week, n1(m.value), n1(m.limit)]} />
      <Section title="HARD safety stock held at its floor" empty="None." rows={c.hard_safety_stock_at_floor} file={`${runId}_hard_buffers`}
               head={['Pool', 'Week', 'Stock', 'Floor']} row={(m) => [m.label, m.week, n1(m.value), n1(m.limit)]} />

      <h2>Every constraint family</h2>
      <ExportTable filename={`${runId}_constraint_families`}>
        <table>
          <thead><tr><th scope="col">Constraint</th><th scope="col">Meaning</th><th scope="col">Kind</th><th scope="col" className="num">Checked</th>
            <th scope="col" className="num">At its limit</th><th scope="col" className="num">Not met</th></tr></thead>
          <tbody>{c.families.map((f) => (
            <tr key={f.family}><th scope="row">{f.name}</th><td className="note">{f.meaning}</td><td>{f.hard ? 'hard' : 'reported'}</td>
              <td className="num">{f.rows}</td><td className="num">{f.at_limit}</td><td className="num">{f.violations}</td></tr>
          ))}</tbody>
        </table>
      </ExportTable>
    </>
  )
}

function Section<T>({ title, empty, rows, file, head, row }:
  { title: string; empty: string; rows: T[]; file: string; head: string[]; row: (r: T) => ReactNode[] }) {
  return (
    <>
      <h2>{title}</h2>
      {rows.length === 0 ? <p>{empty}</p> : (
        <ExportTable filename={file}>
          <table>
            <thead><tr>{head.map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
            <tbody>{rows.map((r, i) => <tr key={i}>{row(r).map((v, j) => <td key={j}>{v}</td>)}</tr>)}</tbody>
          </table>
        </ExportTable>
      )}
    </>
  )
}

// =============================================================================
// Value trace (F-023)
// =============================================================================
const KIND: Record<Part['kind'], string> = {
  OPENING_BOOK: 'external: opening stock', CARRIED: 'carried over', RECEIPT: 'received',
  PURCHASE: 'external: bought', PRODUCTION: 'made here',
}

function TraceTab({ runId }: { runId: string }) {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const pool = { node: params.get('node') ?? '', material: params.get('material') ?? '', period: params.get('period') ?? '' }
  const trail = (params.get('trail') ?? '').split(',').filter(Boolean)
  const { data: starts } = useApi<Starts>(`/runs/${enc(runId)}/results/trace`)
  const { data: t, error, loading } = useApi<Trace>(pool.node ? `/runs/${enc(runId)}/results/trace${query(pool)}` : null)
  const here = `${pool.node}|${pool.material}|${pool.period}`
  const to = (k: PoolKey, keepTrail = true) => `?${new URLSearchParams({ tab: 'trace', ...k,
    trail: keepTrail ? [...trail, here].join(',') : '' })}`

  return (
    <>
      <p>Value accumulates as material moves: every pool (a material at a site in a week) is valued at the weighted average of
        what went into it. Pick a starting point, then follow any part back to where it came from until you reach an
        external source: opening stock at its book value, or a purchase from outside the network.</p>
      {starts && (
        <div className="graph-controls">
          <div>
            <label htmlFor="start-served">Start from served demand</label>
            <select id="start-served" value="" onChange={(e) => e.target.value && navigate(e.target.value)}>
              <option value="">Choose…</option>
              {starts.served.map((s) => <option key={`${s.node}${s.material}`} value={to(s, false)}>{s.label} ({money(s.value)} EUR)</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="start-closing">Or from stock left at the end</label>
            <select id="start-closing" value="" onChange={(e) => e.target.value && navigate(e.target.value)}>
              <option value="">Choose…</option>
              {starts.closing.slice(0, 60).map((s) => <option key={`${s.node}${s.material}`} value={to(s, false)}>{s.label} ({money(s.value)} EUR)</option>)}
            </select>
          </div>
        </div>
      )}
      {!pool.node && <p className="note">Nothing selected yet. You can also trace from the Inventory or Service tables on the Plan tab.</p>}
      {pool.node && <ErrorBanner message={error} />}
      {t && (
        <div aria-busy={loading}>
          {trail.length > 0 && (
            <nav aria-label="Trace so far" className="trail">
              {trail.map((k, i) => {
                const [node, material, period] = k.split('|')
                return <span key={i}><Link to={`?${new URLSearchParams({ tab: 'trace', node, material, period, trail: trail.slice(0, i).join(',') })}`}>
                  {material} @ {node} {period}</Link> → </span>
              })}
              <strong>{t.material} @ {t.node} {t.period}</strong>
            </nav>
          )}
          <h2>{t.material_label} at {t.site}, {t.period}</h2>
          <ul className="tiles">
            <li><span className="note">In the pool</span><strong>{n1(t.pool_quantity)}</strong><span className="note">units</span></li>
            <li><span className="note">Pool value (EUR)</span><strong>{money(t.pool_value_eur)}</strong><span className="note">{money(t.unit_cost_eur)} per unit</span></li>
            <li><span className="note">Where it goes</span><strong>{n1(t.uses.served + t.uses.shipped + t.uses.consumed)}</strong>
              <span className="note">served {n1(t.uses.served)} · shipped {n1(t.uses.shipped)} · consumed {n1(t.uses.consumed)}; {n1(t.uses.closing)} left</span></li>
          </ul>
          <ExportTable filename={`${runId}_trace_${t.node}_${t.material}_${t.period}`}>
            <table>
              <thead><tr><th scope="col">Where the value comes from</th><th scope="col">Kind</th><th scope="col" className="num">Units</th>
                <th scope="col" className="num">Value (EUR)</th><th scope="col" className="num">Share</th><th scope="col">Added on the way</th>
                <th scope="col">Trace back</th></tr></thead>
              <tbody>{t.parts.map((p, i) => (
                <tr key={i}>
                  <td>{p.label}{p.inputs && <ul className="inputs">{p.inputs.map((x) => (
                    <li key={x.material}>{n1(x.quantity)} × {x.material} = {money(x.value)} EUR{' '}
                      <Link to={to(x.link)}>trace input</Link></li>))}</ul>}</td>
                  <td>{KIND[p.kind]}</td>
                  <td className="num">{n1(p.quantity)}</td><td className="num">{money(p.value)}</td>
                  <td className="num"><span className="bar" style={{ width: `${p.share * 100}%` }} aria-hidden="true" />{pct(p.share)}</td>
                  <td className="note">{p.added.map((a) => `${a.component.toLowerCase().replace('_', ' ')} ${money(a.value)}`).join(', ') || '—'}
                    {p.link_value !== undefined && <> (on {money(p.link_value)} sent)</>}</td>
                  <td>{p.link ? <Link to={to(p.link)}>{p.link.material} @ {p.link.node} {p.link.period}</Link>
                    : p.kind === 'PRODUCTION' ? 'see inputs' : <strong>external source</strong>}</td>
                </tr>
              ))}</tbody>
            </table>
          </ExportTable>
          <p className="note">The parts add up to the pool value within {Math.abs(t.residual_eur).toExponential(1)} EUR. Every unit leaving the
            pool, served, shipped, consumed or left in stock, carries the same unit cost of {money(t.unit_cost_eur)} EUR.</p>
          {t.lineage.length > 0 && (
            <details>
              <summary>End-to-end answer for this served demand (the run's cost_lineage.csv)</summary>
              <ExportTable filename={`${runId}_lineage_${t.node}_${t.material}_${t.period}`}>
                <table>
                  <thead><tr><th scope="col">Type</th><th scope="col">From</th><th scope="col">Cost</th><th scope="col" className="num">Value (EUR)</th>
                    <th scope="col" className="num">Share</th></tr></thead>
                  <tbody>{t.lineage.map((l, i) => (
                    <tr key={i}><td>{l.type === 'EXTERNAL_SOURCE' ? 'external source' : 'value added'}</td><td>{l.entity}</td>
                      <td>{l.component.toLowerCase().replace(/_/g, ' ')}</td><td className="num">{money(l.value)}</td><td className="num">{pct(l.share)}</td></tr>
                  ))}</tbody>
                </table>
              </ExportTable>
            </details>
          )}
        </div>
      )}
    </>
  )
}
