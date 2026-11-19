import { Link, NavLink, useSearchParams } from 'react-router'
import { query } from '../api'
import { ErrorBanner, ExportTable, RunTag } from '../components'
import { change, inUnit, money, when } from '../format'
import { runName, runStatus } from '../plain'
import { useApi } from '../hooks'
import type { Benchmark as BenchmarkData, Comparison, MetricRow, Run, RunCard, RunsResponse } from '../types'

// Side-by-side comparisons (CAP-F-020, F-024, F-029, F-031). Two runs are compared only when
// exactly one input differs, so each difference has one cause: the dataset (a data effect)
// or the policy (a policy effect). The server refuses anything else and says why.
// The selection is in the URL: /compare?base=<run>&compare=<run>, /compare/benchmark?run=<run>.

const HEADLINE = ['service_rate', 'weighted_shortage', 'stage_2_value_cost_eur', 'terminal_served_value_eur',
  'closing_inventory_value_eur']
const PLAN = ['shipped_quantity', 'expedited_quantity', 'expedited_share', 'quantity_weighted_lead_weeks',
  'average_inventory_quantity', 'closing_inventory_quantity', 'active_contracts', 'active_shipments',
  'production_quantity', 'active_production_runs', 'surge_quantity', 'boundary_source_quantity']

function Tabs() {
  return (
    <nav className="tabs" aria-label="Comparison type">
      <NavLink to="/compare" end>Two runs</NavLink>
      <NavLink to="/compare/benchmark">BASE vs published benchmark</NavLink>
    </nav>
  )
}

function useSolvedRuns() {
  const { data, error } = useApi<RunsResponse>('/runs?limit=200')
  return { solved: data?.runs.filter((r) => r.state === 'SUCCEEDED') ?? null, error }
}

const runOption = (r: Run) => `${runName(r)} · ${runStatus(r.label).text}`

// The latest run of each (dataset, policy) set against the latest baseline run where exactly
// one input differs: stress scenarios and authored datasets under the same policy, and other
// policies on the same dataset.
function suggestions(solved: Run[]) {
  const latest = new Map<string, Run>()
  for (const r of solved) {
    const k = `${r.dataset_version_id}|${r.policy_configuration_id}`
    if (!latest.has(k)) latest.set(k, r)            // runs come newest first
  }
  const runs = [...latest.values()]
  const baseline = runs.find((r) => r.dataset_version_id.startsWith('BASE@') && r.policy_configuration_id.startsWith('DEFAULT@'))
  if (!baseline) return []
  return runs.filter((r) => r !== baseline).flatMap((r) => {
    const sameData = r.dataset_version_id === baseline.dataset_version_id
    const samePolicy = r.policy_configuration_id === baseline.policy_configuration_id
    if (samePolicy) return [{ base: baseline, compare: r, text: `${r.dataset_version_id} vs ${baseline.dataset_version_id}` }]
    if (sameData) return [{ base: baseline, compare: r, text: `${r.policy_configuration_id} vs ${baseline.policy_configuration_id} on ${r.dataset_version_id}` }]
    return []
  })
}

export function Compare() {
  const [params, setParams] = useSearchParams()
  const base = params.get('base') ?? ''
  const compare = params.get('compare') ?? ''
  const { solved, error: listError } = useSolvedRuns()
  const ready = base && compare
  const { data, error, loading } = useApi<Comparison>(ready ? `/comparisons${query({ base, compare })}` : null)
  const choose = (k: 'base' | 'compare', v: string) => setParams(query({ base, compare, [k]: v }))

  return (
    <>
      <h1>Compare</h1>
      <Tabs />
      <p>Pick two solved runs that differ in <strong>one</strong> thing: the dataset (a stress scenario or an
        edited dataset against its parent, under the same policy) or the policy (a different configuration on the
        same dataset). Then every difference has one cause.</p>
      <ErrorBanner message={listError} />
      {solved && (
        <>
          {suggestions(solved).length > 0 && (
            <p>Suggested: {suggestions(solved).map((s, i) => (
              <span key={s.compare.run_id}>{i > 0 && ' · '}
                <Link to={query({ base: s.base.run_id, compare: s.compare.run_id })}>{s.text}</Link></span>
            ))}</p>
          )}
          <div className="graph-controls">
            {(['base', 'compare'] as const).map((k) => (
              <div key={k}>
                <label htmlFor={k}>{k === 'base' ? 'Base run' : 'Compared with'}</label>
                <select id={k} className="run-choice" value={k === 'base' ? base : compare} onChange={(e) => choose(k, e.target.value)}>
                  <option value="">Choose a succeeded run…</option>
                  {solved.map((r) => <option key={r.run_id} value={r.run_id}>{runOption(r)}</option>)}
                </select>
              </div>
            ))}
          </div>
        </>
      )}
      {ready && <ErrorBanner message={error} />}
      {ready && data && !error && <div aria-busy={loading}><ComparisonView c={data} /></div>}
      {ready && !data && !error && <p className="loading">Comparing…</p>}
    </>
  )
}

function RunCards({ base, comparison }: { base: RunCard; comparison: RunCard }) {
  return (
    <div className="cards">
      {([['Base', base], ['Compared with', comparison]] as const).map(([title, r]) => (
        <section key={title} className="card" aria-label={title}>
          <h3>{title}</h3>
          <p><strong>{r.dataset_version_id}</strong> with <strong>{r.policy_configuration_id}</strong></p>
          <p><RunTag label={r.label} /></p>
          <p className="note"><Link to={`/runs/${encodeURIComponent(r.run_id)}`}>Open the run</Link>, finished {when(r.finished_at)}
            <span className="subtle-id">{r.run_id}</span></p>
        </section>
      ))}
    </div>
  )
}

function MetricTable({ rows, caption, filename }: { rows: MetricRow[]; caption: string; filename: string }) {
  return (
    <ExportTable filename={filename}>
    <table>
      <caption className="note" style={{ textAlign: 'left' }}>{caption}</caption>
      <thead><tr><th scope="col">Metric</th><th scope="col" className="num">Base</th><th scope="col" className="num">Compared</th>
        <th scope="col" className="num">Change</th><th scope="col">What it means</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.metric_name}>
          <th scope="row">{r.label}</th>
          <td className="num">{inUnit(r.base_value, r.unit)}</td>
          <td className="num">{inUnit(r.comparison_value, r.unit)}</td>
          <td className="num">{change(r.absolute_change, r.unit)}</td>
          <td className="note">{r.business_interpretation}</td>
        </tr>
      ))}</tbody>
    </table>
    </ExportTable>
  )
}

function ComparisonView({ c }: { c: Comparison }) {
  const by = Object.fromEntries(c.metrics.map((m) => [m.metric_name, m]))
  const stage2 = by.stage_2_value_cost_eur
  const service = by.service_rate
  const costs = c.metrics.filter((m) => m.metric_name.startsWith('cost_'))
  const moved = costs.filter((m) => Math.abs(m.absolute_change) > 1)
    .sort((a, b) => Math.abs(b.absolute_change) - Math.abs(a.absolute_change))
  const stale = [c.base, c.comparison].filter((r) => !r.label.startsWith('CURRENT'))
  const what = c.kind === 'dataset'
    ? `Same policy (${c.base.policy_configuration_id}), different data: every difference is a data effect.`
    : `Same dataset (${c.base.dataset_version_id}), different policy: every difference is a policy effect.`

  return (
    <>
      <h2>{c.kind === 'dataset'
        ? `${c.comparison.dataset_version_id} vs ${c.base.dataset_version_id}`
        : `${c.comparison.policy_configuration_id} vs ${c.base.policy_configuration_id} on ${c.base.dataset_version_id}`}
        {' '}<span className="tag neutral">{c.effect}</span></h2>
      <p>{what}</p>
      {stale.length > 0 && <p className="banner warn" role="alert">
        {stale.map((r) => `${runName(r)} is ${runStatus(r.label).text.toLowerCase()}`).join('; ')}. The comparison is
        shown, but it is not the current recommendation.</p>}
      <RunCards base={c.base} comparison={c.comparison} />

      <ul className="tiles" aria-label="Headline">
        <li><span className="note">{service.label}</span><strong>{inUnit(service.comparison_value, service.unit)}</strong>
          <span className="note">was {inUnit(service.base_value, service.unit)}</span></li>
        <li><span className="note">{by.weighted_shortage.label}</span><strong>{inUnit(by.weighted_shortage.comparison_value, 'weighted units')}</strong>
          <span className="note">was {inUnit(by.weighted_shortage.base_value, 'weighted units')}</span></li>
        <li><span className="note">{stage2.label}</span><strong>{money(stage2.comparison_value)}</strong>
          <span className="note" title={stage2.explain}>{change(stage2.absolute_change, 'EUR')}
            {stage2.base_value ? ` (${((stage2.absolute_change / stage2.base_value) * 100).toFixed(2)}%)` : ''}</span></li>
      </ul>

      <h2>Service and objective</h2>
      <MetricTable rows={HEADLINE.map((n) => by[n])} filename={`${c.comparison_id}_service`}
                   caption="The planner protects demand first, then makes the total plan cost as low as possible. Each line says what the measure means." />

      <h2>How the plan changed</h2>
      <MetricTable rows={PLAN.map((n) => by[n])} filename={`${c.comparison_id}_plan`}
                   caption="Quantities are over the 12-week horizon." />

      <h2>Cost components that moved</h2>
      {moved.length > 0
        ? <MetricTable rows={moved} filename={`${c.comparison_id}_costs`} caption={`Largest change first; ${costs.length - moved.length} other components changed by less than 1 EUR. Each realised cost is counted once.`} />
        : <p>No cost component changed by more than 1 EUR.</p>}

      <h2>Lanes with the largest flow change</h2>
      <p className="note">Units shipped over the horizon on each lane, from one site to another.</p>
      <ExportTable filename={`${c.comparison_id}_lanes`}>
      <table>
        <thead><tr><th scope="col">From</th><th scope="col">To</th><th scope="col">Mode</th><th scope="col">Expedited</th>
          <th scope="col">Disrupted</th><th scope="col" className="num">Base</th><th scope="col" className="num">Compared</th>
          <th scope="col" className="num">Change</th></tr></thead>
        <tbody>{c.lanes.map((l) => (
          <tr key={l.lane_id}><td>{l.origin}</td><td>{l.destination} <span className="note">({l.lane_id})</span></td>
            <td>{l.mode}</td><td>{l.expedited ? 'yes' : ''}</td>
            <td>{l.disrupted ? 'yes' : ''}</td><td className="num">{inUnit(l.base, 'units')}</td>
            <td className="num">{inUnit(l.comparison, 'units')}</td><td className="num">{change(l.change, 'units')}</td></tr>
        ))}</tbody>
      </table>
      </ExportTable>
      <p><Link to={`/graph?run=${encodeURIComponent(c.comparison.run_id)}`}>Show the compared run's flows on the supply graph</Link></p>

      {c.kind === 'dataset' ? (
        <>
          <h2>What is different in the data</h2>
          {c.disruptions.length === 0 ? <p>No disruption impacts differ; the data change is in the master records.</p> : (
            <ExportTable filename={`${c.comparison_id}_disruptions`}>
            <table>
              <thead><tr><th scope="col">What is hit</th><th scope="col">Weeks</th><th scope="col">What happens</th></tr></thead>
              <tbody>{c.disruptions.map((d, i) => (
                <tr key={i}><td>{String(d.target_label)} {d.target_material_id ? `(${String(d.target_material_id)})` : ''}</td>
                  <td>{String(d.start_period_id)}–{String(d.end_period_id)}</td><td>{String(d.notes)}</td></tr>
              ))}</tbody>
            </table>
            </ExportTable>
          )}
        </>
      ) : (
        <>
          <h2>What is different in the policy</h2>
          <ExportTable filename={`${c.comparison_id}_policy`}>
          <table>
            <thead><tr><th scope="col">Setting</th><th scope="col">Base</th><th scope="col">Compared</th></tr></thead>
            <tbody>{c.policy_changes.map((p) => (
              <tr key={p.setting}><th scope="row"><code>{p.setting}</code></th><td>{JSON.stringify(p.base)}</td>
                <td>{JSON.stringify(p.comparison)}</td></tr>
            ))}</tbody>
          </table>
          </ExportTable>
        </>
      )}
    </>
  )
}

const GRAINS = [['service', 'Service'], ['objective', 'Objective quality'], ['plan', 'Aggregate plan'],
  ['cost', 'Cost components']] as const

export function Benchmark() {
  const [params, setParams] = useSearchParams()
  const run = params.get('run') ?? ''
  const { solved, error: listError } = useSolvedRuns()
  const base = solved?.filter((r) => r.dataset_version_id.startsWith('BASE@')) ?? null
  const { data, error, loading } = useApi<BenchmarkData>(run ? `/runs/${encodeURIComponent(run)}/benchmark` : null)

  return (
    <>
      <h1>Compare</h1>
      <Tabs />
      <p>A BASE run against the published reference benchmark, at the service, objective, aggregate-plan and
        validation grain. The reference is only compared with: it is never a model input, and its allocation is
        not the only right answer, so plan differences are explained rather than counted as failures.</p>
      <ErrorBanner message={listError} />
      {base && (
        <div className="graph-controls">
          <div>
            <label htmlFor="run">BASE run</label>
            <select id="run" className="run-choice" value={run} onChange={(e) => setParams(query({ run: e.target.value }))}>
              <option value="">Choose a succeeded BASE run…</option>
              {base.map((r) => <option key={r.run_id} value={r.run_id}>{runOption(r)}</option>)}
            </select>
          </div>
        </div>
      )}
      {run && <ErrorBanner message={error} />}
      {run && data && !error && <div aria-busy={loading}><BenchmarkView b={data} /></div>}
      {run && !data && !error && <p className="loading">Comparing…</p>}
    </>
  )
}

function BenchmarkView({ b }: { b: BenchmarkData }) {
  const v = b.validation
  return (
    <>
      <p className={`banner ${b.reproduction_pass ? 'ok' : 'error'}`} role={b.reproduction_pass ? undefined : 'alert'}>
        {b.reproduction_pass ? 'Reproduces' : 'Does not reproduce'} {b.benchmark_id}: total plan cost{' '}
        {money(b.rows.find((r) => r.metric === 'stage_2_value_cost_eur')?.run_value)} EUR against a ceiling of{' '}
        {money(b.ceiling_eur)} EUR (reference {money(b.reference_eur)} EUR), with physical and recursive validation{' '}
        {v.run.physical_pass && v.run.recursive_pass ? 'passed' : 'not passed'}.
      </p>
      <p>{b.explanation}</p>
      <p className="note">Rule for plan differences: {b.aggregate_rule}.</p>
      <p><Link to={`/runs/${encodeURIComponent(b.run.run_id)}`}>{runName(b.run)}</Link> <RunTag label={b.run.label} /></p>

      {GRAINS.map(([grain, title]) => (
        <section key={grain} aria-labelledby={`g-${grain}`}>
          <h2 id={`g-${grain}`}>{title}</h2>
          <ExportTable filename={`${b.run.run_id}_benchmark_${grain}`}>
          <table>
            <thead><tr><th scope="col">Metric</th><th scope="col" className="num">This run</th><th scope="col" className="num">Reference</th>
              <th scope="col" className="num">Difference</th><th scope="col">Rule</th></tr></thead>
            <tbody>{b.rows.filter((r) => r.grain === grain).map((r) => (
              <tr key={r.metric}>
                <th scope="row">{r.label}<br /><span className="note">{r.explain}</span></th>
                <td className="num">{inUnit(r.run_value, r.unit)}</td>
                <td className="num">{inUnit(r.reference_value, r.unit)}</td>
                <td className="num">{change(r.difference, r.unit)}</td>
                <td className="note">{r.rule ?? (grain === 'plan' || grain === 'cost' ? 'explained, not a pass/fail test' : '')}</td>
              </tr>
            ))}</tbody>
          </table>
          </ExportTable>
        </section>
      ))}

      <h2>Validation</h2>
      <ExportTable filename={`${b.run.run_id}_benchmark_validation`}>
      <table>
        <thead><tr><th scope="col">Check</th><th scope="col">This run</th><th scope="col">Reference</th></tr></thead>
        <tbody>
          <tr><th scope="row">Physical (quantities)</th><td>{v.run.physical_pass ? 'passed' : 'failed'}</td>
            <td>{v.reference.physical_pass ? 'passed' : 'failed'}</td></tr>
          <tr><th scope="row">Recursive accounting (values)</th><td>{v.run.recursive_pass ? 'passed' : 'failed'}</td>
            <td>{v.reference.recursive_pass ? 'passed' : 'failed'}</td></tr>
          <tr><th scope="row">Checks</th><td>{v.run.checks.toLocaleString('en-GB')} ({v.run.failed_checks} failed)</td>
            <td>{v.reference.checks.toLocaleString('en-GB')}</td></tr>
          <tr><th scope="row">Largest quantity residual</th><td>{v.run.max_quantity_residual.toExponential(2)}</td>
            <td>{v.reference.max_quantity_residual.toExponential(2)}</td></tr>
          <tr><th scope="row">Largest value residual (EUR)</th><td>{v.run.max_value_residual_eur.toExponential(2)}</td>
            <td>{v.reference.max_value_residual_eur.toExponential(2)}</td></tr>
          <tr><th scope="row">Method</th><td>{b.method.run}</td><td>{b.method.reference}</td></tr>
        </tbody>
      </table>
      </ExportTable>
      <p className="note">Neither result claims global optimality or a unique allocation.</p>
    </>
  )
}
