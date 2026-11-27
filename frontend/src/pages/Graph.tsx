import { useEffect, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, query } from '../api'
import { ExportTable, RunTag } from '../components'
import { runName, runStatus } from '../plain'
import type { Approval, ArcLane, GraphArc, GraphResponse, Lane } from '../types'

// Supply graph (CAP-F-011..F-013). The selection lives in the URL (?source=&q=&material=&run=&period=),
// so every view can be bookmarked, shared and reached with the browser's back button. The
// selected arc (&arc=FROM>TO) is in the URL too, but choosing one doesn't reload the network.
const PARAMS = ['source', 'q', 'material', 'run', 'period'] as const
type Selection = Record<(typeof PARAMS)[number], string>
const ZOOMS = [0.6, 0.8, 1, 1.25, 1.5, 2]

// "4 Jan 2027" from "2027-01-04"
const weekStart = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })

export default function Graph() {
  const [params, setParams] = useSearchParams()
  const selection = Object.fromEntries(PARAMS.map((k) => [k, params.get(k) ?? ''])) as Selection
  const key = query(selection)
  const [data, setData] = useState<GraphResponse | null>(null)
  const [loadError, setLoadError] = useState('')
  const [loadedKey, setLoadedKey] = useState<string | null>(null)
  const loading = loadedKey !== key        // the previous view stays on screen, dimmed, until the new one arrives
  const [zoom, setZoom] = useState(1)
  const arcKey = params.get('arc') ?? ''

  useEffect(() => {
    let current = true
    api.get<GraphResponse>(`/graph${key}`)
      .then((d) => { if (current) { setData(d); setLoadError('') } })
      .catch((e) => { if (current) setLoadError(e.message) })
      .finally(() => { if (current) setLoadedKey(key) })
    return () => { current = false }
  }, [key])

  // a link that selects `target`, keeping the dataset, material, run and week
  const link = (target: string, material = selection.material) =>
    query({ source: data?.run ? '' : data?.source ?? selection.source, q: target, material, run: selection.run,
            period: selection.period })
  // a link that selects an arc (its lanes open in the panel below), keeping everything else
  const arcLink = (a: GraphArc) => query({ ...selection, arc: `${a.from}>${a.to}` })

  if (!data) {
    return loadError ? <p className="banner error" role="alert">{loadError}</p> : <p className="loading">Loading the network…</p>
  }

  const { view, facts, found, tiers } = data
  const name = (n: string) => data.node_names[n] ?? n
  const arc = view.arcs.find((a) => `${a.from}>${a.to}` === arcKey) ?? null
  const week = view.periods.find((p) => p.id === data.period)
  const labelled = data.run ? view.arcs.filter((a) => a.quantity) : []

  return (
    <>
      <h1>Supply graph <span className="note">{data.source}{data.source.startsWith('draft:') && ' (unpublished draft)'}</span></h1>
      <Controls key={key} data={data} selection={selection} onShow={(s) => setParams(query(s))} />

      <div aria-live="polite">
        {(loadError || data.error) && <p className="banner error" role="alert">{loadError || data.error}</p>}
      </div>

      <ul className="legend" aria-label="Legend">
        <li><span className="key focus" /> selected</li>
        <li><span className="key up" /> ↑ upstream: supplies it</li>
        <li><span className="key down" /> ↓ downstream: receives from it</li>
        {data.changed.nodes.length > 0 && <li><span className="key changed" /> ✎ changed in this draft</li>}
        {data.run && <li>line thickness and label = units shipped {week ? `in ${week.id} (week of ${weekStart(week.start)})` : 'over the 12 weeks'};
          dotted = approved but not used</li>}
        {view.arcs.some((a) => a.disrupted) && <li><span className="key disrupted" /> ⚠ lane disrupted{week ? ` in ${week.id}` : ''}</li>}
        <li>select a line to see its lanes week by week</li>
        {data.material && <li>only arcs approved for {data.material} are drawn strongly</li>}
      </ul>
      {data.run && <p>Showing the flows of <Link to={`/runs/${encodeURIComponent(data.run.run_id)}`}>{runName(data.run)}</Link>{' '}
        <RunTag label={data.run.label} /></p>}
      {data.changes.length > 0 && <p>{data.changes.length} field change{data.changes.length !== 1 && 's'} in this draft
        touch {data.changed.nodes.length} site{data.changed.nodes.length !== 1 && 's'}; see{' '}
        <Link to={`/datasets/${encodeURIComponent(data.lineage)}`}>the draft</Link>.</p>}

      <div className="zoom" role="group" aria-label="Zoom">
        <button type="button" className="secondary small" onClick={() => setZoom(ZOOMS[Math.max(0, ZOOMS.indexOf(zoom) - 1)])}
                disabled={zoom === ZOOMS[0]} aria-label="Zoom out">−</button>
        <span aria-live="polite">{Math.round(zoom * 100)}%</span>
        <button type="button" className="secondary small" onClick={() => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, ZOOMS.indexOf(zoom) + 1)])}
                disabled={zoom === ZOOMS[ZOOMS.length - 1]} aria-label="Zoom in">+</button>
        <button type="button" className="secondary small" onClick={() => setZoom(1)}>Reset</button>
      </div>
      <div className="graph-wrap" aria-busy={loading}>
        <svg className="graph" viewBox={`0 0 ${view.width} ${view.height}`} width={view.width * zoom} height={view.height * zoom}
             role="group" aria-label={`Supply network of ${data.source}, tiers left to right. Each site is a link: select it to trace it.`}>
          {view.columns.map(([x, label]) => <text key={label} className="col" x={x} y={18}>{label}</text>)}
          <g className="arcs">
            {view.arcs.map((a) => (
              <Link key={`${a.from}-${a.to}`} to={arcLink(a)} className="arc-link"
                    aria-label={`Lanes from ${a.from} ${name(a.from)} to ${a.to} ${name(a.to)}${a.quantity ? `, ${a.quantity} units shipped` : ''}${a.disrupted ? ', disrupted' : ''}`}>
                <title>{`${name(a.from)} → ${name(a.to)}: ${a.materials.join(', ')}${a.quantity !== null ? `; shipped ${a.quantity}` : ''}${a.disrupted ? '; disrupted' : ''}${a.changed ? '; changed in draft' : ''}`}</title>
                <path d={a.d} className="hit" />
                <path d={a.d} strokeWidth={a.width}
                      className={['arc', a.role, a.changed && 'changed', a.disrupted && 'disrupted', a.quantity === 0 && 'unused',
                        arc === a && 'selected'].filter(Boolean).join(' ')} />
              </Link>
            ))}
          </g>
          <g className="arc-labels" aria-hidden="true">
            {labelled.map((a) => (
              <text key={`${a.from}-${a.to}`} x={a.mid[0]} y={a.mid[1] - 3}>{a.disrupted ? '⚠ ' : ''}{Math.round(a.quantity!).toLocaleString('en-GB')}</text>
            ))}
          </g>
          {view.nodes.map((n) => {
            const mark = n.role === 'focus' ? '★ ' : n.role === 'up' ? '↑ ' : n.role === 'down' ? '↓ ' : ''
            const roleText = { focus: ', selected', up: ', upstream', down: ', downstream', dim: '', '': '' }[n.role]
            return (
              <Link key={n.id} to={link(n.id)} className={['node', n.role, n.changed && 'changed'].filter(Boolean).join(' ')}
                    aria-label={`${n.id} ${n.name}, ${tiers[n.tier]}${roleText}${n.changed ? ', changed in draft' : ''}`}>
                <title>{`${n.id} · ${n.name}`}</title>
                <rect x={n.x} y={n.y} width={view.box_w} height={view.box_h} rx={5} />
                {twoLines(`${mark}${n.name}${n.changed ? ' ✎' : ''}`).map((line, i) => (
                  <text key={i} x={n.x + 8} y={n.y + 15 + i * 14} className="title">{line}</text>
                ))}
                <text x={n.x + 8} y={n.y + 45} className="detail">{n.id} · {n.detail}</text>
              </Link>
            )
          })}
        </svg>
      </div>

      {arc && <ArcPanel arc={arc} data={data} link={link} name={name} close={query(selection)} />}

      <div className="graph-panels">
        <section aria-labelledby="facts-h">
          {found?.kind === 'node' && facts ? <NodePanel data={data} link={link} name={name} />
            : found?.kind === 'supplier' && data.supplier ? (
              <>
                <h2 id="facts-h">{found.id} · {String(data.supplier.supplier_name)}</h2>
                <p><Link to={`/datasets/${encodeURIComponent(data.lineage)}/supplier_organisations/record?key=${encodeURIComponent(found.id)}`}>Record and history</Link></p>
                <table><tbody>
                  <tr><th scope="row">Headquarters</th><td>{data.supplier.hq_country_code} · {data.supplier.region_code}</td></tr>
                  <tr><th scope="row">Financial risk</th><td>{data.supplier.financial_risk_band}</td></tr>
                  <tr><th scope="row">Recovery time</th><td>{data.supplier.recovery_time_weeks} weeks</td></tr>
                  <tr><th scope="row">Open-cost programme</th><td>{data.supplier.open_cost_participant_flag ? 'yes' : 'no'}</td></tr>
                </tbody></table>
                <h3>Sites</h3>
                <ul>{data.supplier.sites.map((n) => <li key={n}><Link to={link(n)}>{n} {name(n)}</Link></li>)}</ul>
              </>
            ) : found?.kind === 'material' && data.material_facts ? (
              <>
                <h2 id="facts-h">{found.id} · {String(data.material_facts.material_name)}</h2>
                <p><Link to={`/datasets/${encodeURIComponent(data.lineage)}/materials/record?key=${encodeURIComponent(found.id)}`}>Record and history</Link></p>
                <table><tbody>
                  <tr><th scope="row">Stage, family</th><td>{data.material_facts.material_stage}, {data.material_facts.material_family}</td></tr>
                  <tr><th scope="row">Criticality</th><td>{data.material_facts.criticality_class}</td></tr>
                  <tr><th scope="row">Unit</th><td>{data.material_facts.uom}</td></tr>
                </tbody></table>
                <p>Highlighted: every site that makes, buys or sells it, with what it is made from (upstream) and what it goes into (downstream).</p>
              </>
            ) : (
              <>
                <h2 id="facts-h">Explore the network</h2>
                <p>Select a site in the graph, or search above, to see its facts and trace what supplies it and what it
                  supplies. For a plant, the demand table traces each part back through the components it is made from.</p>
              </>
            )}
        </section>

        <section aria-labelledby="trace-h">
          <h2 id="trace-h">Trace{data.material && ` of ${data.material}`}</h2>
          {found ? (
            <>
              <TraceList title="↑ Upstream" nodes={view.upstream} link={link} name={name} tiers={tiers} data={data} />
              <TraceList title="↓ Downstream" nodes={view.downstream} link={link} name={name} tiers={tiers} data={data} />
            </>
          ) : <p className="note">Nothing selected.</p>}
        </section>
      </div>
    </>
  )
}

function Controls({ data, selection, onShow }: { data: GraphResponse; selection: Selection; onShow: (s: Selection) => void }) {
  const [form, setForm] = useState<Selection>({ ...selection, source: data.source })
  const set = (k: keyof Selection) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value })

  function submit(e: FormEvent) {
    e.preventDefault()
    onShow({ ...form, source: form.run ? '' : form.source })
  }

  return (
    <form className="graph-controls" role="search" onSubmit={submit}>
      <div>
        <label htmlFor="source">Dataset</label>
        <select id="source" value={form.source} onChange={set('source')} disabled={!!form.run}
                aria-describedby={form.run ? 'source-note' : undefined}>
          <optgroup label="Published versions">
            {data.versions.map((v) => <option key={v} value={v}>{v}</option>)}
          </optgroup>
          <optgroup label="Current drafts">
            {data.lineages.map((l) => <option key={l} value={`draft:${l}`}>{l} draft</option>)}
          </optgroup>
        </select>
        {form.run && <p className="note" id="source-note">Set by the run: results are shown on the data they were solved with.</p>}
      </div>
      <div>
        <label htmlFor="q">Find a site, plant, supplier or material</label>
        <input id="q" value={form.q} onChange={set('q')} list="entities" autoComplete="off"
               placeholder="e.g. Dortmund, NODE-0001, MAT-0029" />
        <datalist id="entities">{data.entities.map((e) => <option key={e.id} value={`${e.id} ${e.label}`} />)}</datalist>
      </div>
      <div>
        <label htmlFor="material">Follow one material (optional)</label>
        <select id="material" value={form.material} onChange={set('material')}>
          <option value="">All materials</option>
          {data.materials.map((m) => <option key={m.id} value={m.id}>{m.id} {m.name}</option>)}
        </select>
      </div>
      <div>
        <label htmlFor="period">Planning week</label>
        <select id="period" value={form.period} onChange={set('period')}>
          <option value="">All 12 weeks</option>
          {data.view.periods.map((p) => <option key={p.id} value={p.id}>{p.id} · week of {weekStart(p.start)}</option>)}
        </select>
      </div>
      <div>
        <label htmlFor="run">Show solved flows of</label>
        <select id="run" value={form.run} onChange={set('run')}>
          <option value="">No run</option>
          {data.solved.map((r) => <option key={r.run_id} value={r.run_id}>{runName(r)} ({runStatus(r.label).text})</option>)}
        </select>
      </div>
      <div className="actions">
        <button type="submit">Show</button>{' '}
        <Link to={query({ source: data.source })}>Clear</Link>
      </div>
    </form>
  )
}

type LinkFn = (target: string, material?: string) => string

function NodePanel({ data, link, name }: { data: GraphResponse; link: LinkFn; name: (n: string) => string }) {
  const f = data.facts!
  const n = f.node
  const id = String(n.node_id)
  const lanes: Lane[] = [...f.lanes_in, ...f.lanes_out]
  const mine = data.changes.filter((c) => `${c.business_key} ${c.old_value ?? ''} ${c.new_value ?? ''}`.includes(id))
  return (
    <>
      <h2 id="facts-h">{id} · {String(n.node_name)}</h2>
      <p>
        <Link to={`/datasets/${encodeURIComponent(data.lineage)}/network_nodes/record?key=${encodeURIComponent(id)}`}>Record and history</Link>
        {f.supplier && <> · supplier <Link to={link(String(f.supplier.supplier_id))}>{String(f.supplier.supplier_name)}</Link></>}
      </p>
      <table><tbody>
        <tr><th scope="row">Type, tier</th><td>{n.node_type}, {data.tiers[String(n.node_tier)]}</td></tr>
        <tr><th scope="row">Location</th><td>{n.country_code} · {n.region_code} · {n.timezone}</td></tr>
        <tr><th scope="row">Site risk score</th><td>{n.site_risk_score}</td></tr>
        <tr><th scope="row">Processing / external boundary</th>
          <td>{n.processing_capability_flag ? 'yes' : 'no'} / {n.external_boundary_flag ? 'yes' : 'no'}</td></tr>
        {f.supplier && <tr><th scope="row">Supplier risk</th>
          <td>financial {f.supplier.financial_risk_band}, recovery {f.supplier.recovery_time_weeks} weeks</td></tr>}
        {f.plant && <tr><th scope="row">Plant</th><td>{f.plant.primary_role}; priority weight {f.plant.plant_priority_weight}</td></tr>}
      </tbody></table>

      {f.demand.length > 0 && <>
        <h3>Demand over the horizon</h3>
        <table>
          <thead><tr><th scope="col">Material</th><th scope="col" className="num">Quantity</th><th scope="col">Trace</th></tr></thead>
          <tbody>{f.demand.map(([m, mname, qty]) => (
            <tr key={m}><td>{m} {mname}</td><td className="num">{qty}</td>
              <td><Link to={link(id, m)}>where it comes from</Link></td></tr>
          ))}</tbody>
        </table>
      </>}

      {f.makes.length > 0 && <>
        <h3>Makes</h3>
        <ul>{f.makes.map((r) => (
          <li key={r.recipe_id}>{r.output} {r.output_name} from {r.inputs.map(([m]) => m).join(', ')}{' '}
            <span className="note">({r.recipe_id})</span></li>
        ))}</ul>
      </>}

      <ApprovalTable title="Approved to buy" party="From" rows={f.buys} link={link} />
      <ApprovalTable title="Approved to sell" party="To" rows={f.sells} link={link} />

      {lanes.length > 0 && <>
        <h3>Shipping lanes</h3>
        <ExportTable filename={`${id}_lanes`}>
        <table>
          <thead><tr><th scope="col">From</th><th scope="col">To</th><th scope="col">Mode</th>
            <th scope="col" className="num">Transit days</th><th scope="col" className="num">Weekly capacity</th>
            <th scope="col" className="num">Reliability</th></tr></thead>
          <tbody>{lanes.map((l) => (
            <tr key={l.lane_id}>
              <td><Link to={link(l.origin_node_id)}>{name(l.origin_node_id)}</Link></td>
              <td><Link to={link(l.destination_node_id)}>{name(l.destination_node_id)}</Link>{' '}
                <span className="note">({l.lane_id})</span>
                {l.expedited_flag && <> <span className="tag warn">expedited</span></>}</td>
              <td>{l.transport_mode}</td>
              <td className="num">{l.base_transit_days}</td><td className="num">{l.weekly_capacity}</td>
              <td className="num">{l.reliability_score}</td>
            </tr>
          ))}</tbody>
        </table>
        </ExportTable>
      </>}

      {data.node_flows && <>
        <h3>Shipped in this plan{data.period && `, dispatched in ${data.period}`}</h3>
        {data.node_flows.in.length + data.node_flows.out.length === 0 ? <p className="note">This plan ships nothing to or from this site.</p> : (
          <table>
            <thead><tr><th scope="col">Direction</th><th scope="col">Site</th><th scope="col" className="num">Quantity</th></tr></thead>
            <tbody>
              {data.node_flows.in.map(([s, q]) => <tr key={`in-${s}`}><td>in from</td><td><Link to={link(s)}>{s}</Link> {name(s)}</td><td className="num">{q}</td></tr>)}
              {data.node_flows.out.map(([b, q]) => <tr key={`out-${b}`}><td>out to</td><td><Link to={link(b)}>{b}</Link> {name(b)}</td><td className="num">{q}</td></tr>)}
            </tbody>
          </table>
        )}
      </>}

      {mine.length > 0 && <>
        <h3>Changed in this draft</h3>
        <ul>{mine.map((c, i) => (
          <li key={i}>{c.change_type} {c.master_name} {c.business_key} {c.field_name}: {c.old_value || '—'} → {c.new_value || '—'}</li>
        ))}</ul>
      </>}
    </>
  )
}

function ApprovalTable({ title, party, rows, link }: { title: string; party: string; rows: Approval[]; link: LinkFn }) {
  if (rows.length === 0) return null
  return (
    <>
      <h3>{title}</h3>
      <table>
        <thead><tr><th scope="col">{party}</th><th scope="col">Material</th><th scope="col">Status</th>
          <th scope="col" className="num">Max share</th></tr></thead>
        <tbody>{rows.map(([site, m, mname, status, share]) => (
          <tr key={`${site}-${m}`}><td><Link to={link(site)}>{site}</Link></td><td>{m} {mname}</td><td>{status}</td>
            <td className="num">{share ?? '—'}</td></tr>
        ))}</tbody>
      </table>
    </>
  )
}

function TraceList({ title, nodes, link, name, tiers, data }:
  { title: string; nodes: string[]; link: LinkFn; name: (n: string) => string; tiers: Record<string, string>; data: GraphResponse }) {
  const tierOf = (n: string) => data.view.nodes.find((x) => x.id === n)?.tier ?? ''
  return (
    <>
      <h3>{title} ({nodes.length})</h3>
      {nodes.length === 0 ? <p className="note">None.</p> : (
        <ul className="trace">{nodes.map((n) => (
          <li key={n}><Link to={link(n)}>{n}</Link> {name(n)} <span className="note">{tiers[tierOf(n)]}</span></li>
        ))}</ul>
      )}
    </>
  )
}

// The lanes behind one arc, week by week (lead review: more detail on lanes and per planning
// week). Capacity, transit and freight are after the dataset's disruption impacts; "shipped" is
// what the shown run dispatched in that week.
function ArcPanel({ arc, data, link, name, close }:
  { arc: GraphArc; data: GraphResponse; link: LinkFn; name: (n: string) => string; close: string }) {
  const start = Object.fromEntries(data.view.periods.map((p) => [p.id, weekStart(p.start)]))
  return (
    <section className="arc-panel" aria-labelledby="arc-h">
      <h2 id="arc-h">
        <Link to={link(arc.from)}>{name(arc.from)}</Link> <span className="note">({arc.from})</span> →{' '}
        <Link to={link(arc.to)}>{name(arc.to)}</Link> <span className="note">({arc.to})</span>
      </h2>
      <p>Approved materials: {arc.materials.join(', ')}.{' '}
        {data.run && <>Shipped {data.period ? `in ${data.period}` : 'over the 12 weeks'}: <strong>{(arc.quantity ?? 0).toLocaleString('en-GB')}</strong> units. </>}
        <Link to={close}>Close</Link></p>
      {arc.lanes.length === 0 && <p className="note">No shipping lane is defined between these sites, so nothing can move on this approval.</p>}
      {arc.lanes.map((l) => <LaneWeeks key={l.lane_id} lane={l} start={start} period={data.period} hasRun={!!data.run} />)}
    </section>
  )
}

function LaneWeeks({ lane: l, start, period, hasRun }:
  { lane: ArcLane; start: Record<string, string>; period: string; hasRun: boolean }) {
  return (
    <>
      <h3>{l.mode} lane <span className="note">({l.lane_id})</span>{l.expedited && <> <span className="tag warn">expedited</span></>}</h3>
      <p className="note">{l.distance_km.toLocaleString('en-GB')} km · {l.transit_days} days in transit (normal) ·
        {' '}{l.weekly_capacity.toLocaleString('en-GB')} units a week · freight {l.freight_per_unit} {l.currency} per unit
        {' '}+ {l.fixed_shipment_cost.toLocaleString('en-GB')} {l.currency} per shipment · reliability {l.reliability}%</p>
      {l.disruptions.length > 0 && <p className="banner warn">⚠ Disrupted in this dataset: {l.disruptions.join('; ')}</p>}
      <ExportTable filename={`${l.lane_id}_weeks`}>
        <table>
          <thead><tr><th scope="col">Week</th><th scope="col">Starts</th><th scope="col" className="num">Capacity</th>
            <th scope="col" className="num">Transit days</th><th scope="col" className="num">Freight per unit ({l.currency})</th>
            {hasRun && <><th scope="col" className="num">Shipped</th><th scope="col" className="num">Capacity used</th></>}
            <th scope="col">Status</th></tr></thead>
          <tbody>{l.weeks.map((w) => (
            <tr key={w.period} className={w.period === period ? 'current' : undefined}
                aria-current={w.period === period ? 'true' : undefined}>
              <th scope="row">{w.period}</th><td>{start[w.period]}</td>
              <td className="num">{w.capacity.toLocaleString('en-GB')}</td>
              <td className="num">{w.transit_days}</td><td className="num">{w.freight_per_unit}</td>
              {hasRun && <><td className="num">{(w.shipped ?? 0).toLocaleString('en-GB')}</td>
                <td className="num">{w.capacity > 0 ? `${(((w.shipped ?? 0) / w.capacity) * 100).toFixed(0)}%` : '—'}</td></>}
              <td>{w.capacity === 0 ? 'closed' : w.disrupted ? '⚠ disrupted' : 'normal'}</td>
            </tr>
          ))}</tbody>
        </table>
      </ExportTable>
    </>
  )
}

// A site name on up to two lines of about 30 characters, split between words
function twoLines(text: string, width = 31): string[] {
  if (text.length <= width) return [text]
  const cut = text.lastIndexOf(' ', width)
  const first = text.slice(0, cut > 0 ? cut : width)
  const rest = text.slice(first.length).trim()
  return [first, rest.length > width ? `${rest.slice(0, width - 1)}…` : rest]
}
