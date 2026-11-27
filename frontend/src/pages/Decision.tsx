import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { query } from '../api'
import { ErrorBanner, ExportTable, RunTag } from '../components'
import { change, inUnit, money, shortage, when } from '../format'
import { runName, runStatus, solverWords } from '../plain'
import { useApi } from '../hooks'
import { useGlossary } from '../glossary'
import type { DecisionSummary, RunsResponse } from '../types'

// Decision summary (CAP-F-026): the selected versions, what changed, the plan, its validation,
// the trade-off against a baseline run, a recommendation, who has authority to act and the
// limitations, on one page. Everything comes from stored evidence; the generated
// recommendation is a fixed-rule reading of it, and the planner's own judgement is added in
// the box below before the summary is downloaded. URL: /decision?run=<run>&baseline=<run|none>.

const TRADE = ['service_rate', 'weighted_shortage', 'stage_2_value_cost_eur', 'closing_inventory_quantity',
  'average_inventory_quantity', 'expedited_quantity', 'active_contracts']

export default function Decision() {
  const [params, setParams] = useSearchParams()
  const run = params.get('run') ?? ''
  const baseline = params.get('baseline') ?? ''
  const { data: list, error: listError } = useApi<RunsResponse>('/runs?limit=200')
  const solved = list?.runs.filter((r) => r.state === 'SUCCEEDED') ?? []
  const { data, error, loading } = useApi<DecisionSummary>(run ? `/runs/${encodeURIComponent(run)}/decision${query({ baseline })}` : null)
  const [note, setNote] = useState('')

  function download() {
    if (!data) return
    const md = note.trim()
      ? data.markdown.replace('\n## Versions', `\n## Planner's recommendation\n\n${note.trim()}\n\n## Versions`)
      : data.markdown
    const url = URL.createObjectURL(new Blob([md], { type: 'text/markdown;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `decision_summary_${data.run.run_id}.md`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <>
      <h1>Decision summary</h1>
      <p>Pick the run to decide on. The baseline is a run that differs in exactly one input, so the trade-off has one
        cause; the best match is chosen for you.</p>
      <ErrorBanner message={listError} />
      <div className="graph-controls no-print">
        <div>
          <label htmlFor="run">Run</label>
          <select id="run" className="run-choice" value={run} onChange={(e) => setParams(query({ run: e.target.value }))}>
            <option value="">Choose a succeeded run…</option>
            {solved.map((r) => <option key={r.run_id} value={r.run_id}>
              {runName(r)} · {runStatus(r.label).text}</option>)}
          </select>
        </div>
        {data && (
          <div>
            <label htmlFor="baseline">Compared with</label>
            <select id="baseline" className="run-choice" value={baseline || data.comparison?.base.run_id || 'none'}
                    onChange={(e) => setParams(query({ run, baseline: e.target.value }))}>
              <option value="none">No baseline</option>
              {data.baselines.map((b) => <option key={b.run_id} value={b.run_id}>
                {b.dataset_version_id} with {b.policy_configuration_id}</option>)}
            </select>
          </div>
        )}
      </div>
      {run && <ErrorBanner message={error} />}
      {run && !data && !error && <p className="loading">Building the summary…</p>}
      {data && <div aria-busy={loading}><Summary s={data} note={note} setNote={setNote} download={download} /></div>}
    </>
  )
}

function Summary({ s, note, setNote, download }:
  { s: DecisionSummary; note: string; setNote: (v: string) => void; download: () => void }) {
  const { run, versions: v, plan: p, validation: val, recommendation: rec, comparison: c } = s
  const { label, explain } = useGlossary()
  const kind = rec.verdict === 'ACT' ? 'ok' : rec.verdict === 'DO NOT ACT' ? 'error' : 'warn'
  const by = Object.fromEntries((c?.metrics ?? []).map((m) => [m.metric_name, m]))
  const costs = (c?.metrics ?? []).filter((m) => m.metric_name.startsWith('cost_') && Math.abs(m.absolute_change) > 1)

  return (
    <>
      <h2>{run.dataset_version_id} with {run.policy_configuration_id} <RunTag label={run.label} /></h2>

      <section aria-labelledby="rec-h">
        <h2 id="rec-h">Recommendation</h2>
        <p className={`banner ${kind}`}><strong>{rec.verdict}.</strong> {rec.text}</p>
        {rec.why && rec.why.length > 0 && <>
          <h3>Why {rec.verdict === 'ACT' ? 'this verdict' : `"${rec.verdict.toLowerCase()}"`}: what the solver proved</h3>
          <ul>{rec.why.map((w) => <li key={w}>{w}</li>)}</ul>
        </>}
        <p className="note">{rec.basis}</p>
        <label htmlFor="note">Planner's recommendation (added to the download)</label>
        <textarea id="note" rows={4} cols={90} value={note} onChange={(e) => setNote(e.target.value)}
                  placeholder="Your judgement: what to do, when, and on what condition." />
        <p className="no-print"><button type="button" onClick={download}>Download summary (Markdown)</button>{' '}
          <button type="button" className="secondary" onClick={() => window.print()}>Print</button></p>
      </section>

      <h2>Versions</h2>
      <ExportTable filename={`${run.run_id}_decision_versions`}>
        <table>
          <thead><tr><th scope="col"></th><th scope="col">Version</th><th scope="col">By</th><th scope="col">When</th>
            <th scope="col">Purpose / reason</th><th scope="col">Content hash</th></tr></thead>
          <tbody>
            <tr><th scope="row">Dataset</th>
              <td>{v.dataset.dataset_version_id}{v.dataset.parent_dataset_version_id && <span className="note"> (parent {v.dataset.parent_dataset_version_id})</span>}
                {v.dataset.withdrawn_at && <> <span className="tag bad">withdrawn</span></>}</td>
              <td>{v.dataset.published_by}</td><td>{when(v.dataset.published_at)}</td><td>{v.dataset.purpose}</td>
              <td><code>{v.dataset.dataset_content_hash.slice(0, 12)}</code></td></tr>
            <tr><th scope="row">Policy</th><td>{v.policy.policy_configuration_id}</td><td>{v.policy.created_by}</td>
              <td>{when(v.policy.created_at)}</td><td>{v.policy.reason}</td><td><code>{v.policy.content_hash.slice(0, 12)}</code></td></tr>
            <tr><th scope="row">Run</th><td><Link to={`/runs/${encodeURIComponent(run.run_id)}`}>{runName(run)}</Link>
              <span className="subtle-id">{run.run_id}</span></td>
              <td>{run.requested_by}</td><td>{when(run.finished_at)}</td><td>{run.purpose}</td><td></td></tr>
          </tbody>
        </table>
      </ExportTable>

      <h2>What changed</h2>
      {s.data_changes.parent && <>
        <p>{s.data_changes.records} record{s.data_changes.records !== 1 && 's'} changed against {s.data_changes.parent}:</p>
        <ExportTable filename={`${run.run_id}_decision_data_changes`}>
          <table>
            <thead><tr><th scope="col">Change</th><th scope="col">Record</th><th scope="col">Field</th>
              <th scope="col">Was</th><th scope="col">Now</th><th scope="col">Reason</th></tr></thead>
            <tbody>{s.data_changes.rows.map((r, i) => (
              <tr key={i}><td>{r.change_type}</td><td>{r.master_name.replace(/_/g, ' ')} {r.business_key}
                {r.record_label && <><br /><span className="note">{r.record_label}</span></>}</td><td>{r.field_name}</td>
                <td>{r.old_value ?? '—'}</td><td>{r.new_value ?? '—'}</td><td className="note">{r.change_reason}</td></tr>
            ))}</tbody>
          </table>
        </ExportTable>
      </>}
      {c?.kind === 'dataset' && c.disruptions.length > 0 && <>
        <p>Disruptions in {c.comparison.dataset_version_id} that {c.base.dataset_version_id} doesn't have:</p>
        <ul>{c.disruptions.map((d, i) => <li key={i}>{String(d.target_label)}, {String(d.start_period_id)}–{String(d.end_period_id)}: {String(d.notes)}</li>)}</ul>
      </>}
      {c?.kind === 'configuration' && <>
        <p>Policy settings that differ from {c.base.policy_configuration_id}:</p>
        <ul>{c.policy_changes.map((x) => <li key={x.setting}><code>{x.setting}</code>: {JSON.stringify(x.base)} → {JSON.stringify(x.comparison)}</li>)}</ul>
      </>}
      {!s.data_changes.parent && !c && <p>No baseline chosen and the dataset has no parent version.</p>}

      <h2>The plan</h2>
      <ul className="tiles">
        <li><span className="note">{label('service_rate')}</span><strong>{(p.service_rate * 100).toFixed(2)}%</strong>
          <span className="note">{p.served_quantity.toFixed(1)} of {p.demand_quantity.toFixed(1)} units</span></li>
        <li><span className="note">{label('weighted_shortage')}</span><strong>{shortage(p.weighted_shortage)}</strong>
          <span className="note">critical parts served {p.critical_service_rate !== null ? `${(p.critical_service_rate * 100).toFixed(1)}%` : '—'}</span></li>
        <li><span className="note">{label('stage_2_value_cost_eur')}</span><strong>{money(p.stage_2_value_cost_eur)}</strong>
          <span className="note">{explain('stage_2_value_cost_eur')}</span></li>
        <li><span className="note">Stock left after week 12 (P12)</span><strong>{p.closing_inventory_quantity.toFixed(0)}</strong>
          <span className="note">units, {money(p.closing_inventory_value_eur)} EUR</span></li>
      </ul>

      {c && <>
        <h2>Trade-off against {c.base.dataset_version_id} · {c.base.policy_configuration_id} <span className="tag neutral">{c.effect}</span></h2>
        <ExportTable filename={`${run.run_id}_decision_tradeoff`}>
          <table>
            <thead><tr><th scope="col">Measure</th><th scope="col" className="num">Baseline</th><th scope="col" className="num">This run</th>
              <th scope="col" className="num">Change</th><th scope="col">What it means</th></tr></thead>
            <tbody>{[...TRADE.map((n) => by[n]).filter(Boolean), ...costs].map((m) => (
              <tr key={m.metric_name}><th scope="row">{m.label}</th>
                <td className="num">{inUnit(m.base_value, m.unit)}</td><td className="num">{inUnit(m.comparison_value, m.unit)}</td>
                <td className="num">{change(m.absolute_change, m.unit)}</td><td className="note">{m.business_interpretation}</td></tr>
            ))}</tbody>
          </table>
        </ExportTable>
        <p><Link to={`/compare${query({ base: c.base.run_id, compare: c.comparison.run_id })}`}>Full comparison</Link></p>
      </>}

      <h2>Demand at risk</h2>
      {s.demand_at_risk.length === 0 ? <p>None: all demand is served.</p> : (
        <ExportTable filename={`${run.run_id}_decision_demand_at_risk`}>
          <table>
            <thead><tr><th scope="col">Plant</th><th scope="col">Material</th><th scope="col" className="num">Units short</th><th scope="col">Weeks</th></tr></thead>
            <tbody>{s.demand_at_risk.map((d) => (
              <tr key={`${d.plant}-${d.material}`}><td>{d.plant_name} <span className="note">({d.plant})</span></td>
                <td>{d.material_name} <span className="note">({d.material})</span></td><td className="num">{d.shortage.toFixed(2)}</td><td>{d.weeks}</td></tr>
            ))}</tbody>
          </table>
        </ExportTable>
      )}

      <h2>Validation</h2>
      <ul>
        <li>Independent validation <strong>{val.validation_pass ? 'passed' : 'failed'}</strong>: {val.failed_checks} failed checks,
          {' '}{val.hard_violations} hard-constraint violations; largest residuals {val.max_quantity_residual.toExponential(1)} units
          and {val.max_value_residual_eur.toExponential(1)} EUR.</li>
        {val.benchmark_pass !== null && <li>BASE benchmark {val.benchmark_pass ? 'reproduced' : 'not reproduced'}.</li>}
        <li>Solver: {solverWords(val.solver_status)}; {val.classification === 'HEURISTIC'
          ? 'a heuristic method: checked plans, the best one not proven' : `method ${val.classification}`}.{' '}
          <Link to={`/runs/${encodeURIComponent(run.run_id)}`}>How the plan was solved</Link></li>
      </ul>

      <h2>Authority</h2>
      <ExportTable filename={`${run.run_id}_decision_authority`}>
        <table>
          <thead><tr><th scope="col">Decided so far</th><th scope="col">By</th><th scope="col">Role</th></tr></thead>
          <tbody>{s.authority.so_far.map((a, i) => <tr key={i}><td>{a.step}</td><td>{a.by}</td><td>{a.role}</td></tr>)}</tbody>
        </table>
      </ExportTable>
      <table>
        <thead><tr><th scope="col">Needed to act</th><th scope="col">Role</th><th scope="col">Held by</th></tr></thead>
        <tbody>{s.authority.needed.map((a) => (
          <tr key={a.role}><td>{a.for}</td><td>{a.role}</td><td>{a.holders.join(', ') || <strong>nobody yet</strong>}</td></tr>
        ))}</tbody>
      </table>

      <h2>Limitations</h2>
      <ul>{s.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>
    </>
  )
}
