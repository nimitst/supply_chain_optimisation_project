import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { api } from '../api'
import { ErrorBanner, ExportTable, RunTag } from '../components'
import { money, shortage, when } from '../format'
import { useApi } from '../hooks'
import { useGlossary } from '../glossary'
import { methodWords, outcome, runName, solverWords } from '../plain'
import { FINAL_STATES, type RunDetail as Detail, type SolveStory } from '../types'

// One run: its pinned inputs, outcome, metrics, exceptions, state history and evidence files.
// Polls every 5 seconds until the run reaches a final state.
export default function RunDetail() {
  const runId = useParams().runId ?? ''
  const path = `/runs/${encodeURIComponent(runId)}`
  const [finishedRun, setFinishedRun] = useState('')        // polling stops once this run is final
  const { data, error, reload } = useApi<Detail>(path, finishedRun === runId ? 0 : 5000)
  const { label, explain } = useGlossary()
  const final = data?.run.run_id === runId && FINAL_STATES.includes(data.run.state)
  if (final && finishedRun !== runId) setFinishedRun(runId)

  if (!data) return error ? <ErrorBanner message={error} /> : <p className="loading">Loading {runId}…</p>
  const { run, metrics, bench, exceptions, events, evidence, solve } = data
  const validation = run.validation_pass ? 'passed' : run.validation_pass === false ? 'failed' : '—'

  return (
    <>
      <p><Link to="/runs">Solve runs</Link> › {runName(run)}</p>
      <h1>{run.dataset_version_id} with {run.policy_configuration_id}</h1>
      <p>
        <RunTag label={run.label} />{' '}
        {run.freshness && run.freshness !== 'CURRENT' && <span className="note">{run.freshness}</span>}
        {!final && <span className="note"> · updates every 5 seconds</span>}
        <span className="subtle-id">Run {run.run_id}</span>
      </p>
      <p className="lead">{outcome(run)}</p>
      {run.state === 'SUCCEEDED' && (
        <p className="actions-row">
          <Link className="button" to={`/runs/${encodeURIComponent(run.run_id)}/results`}>See the plan</Link>{' '}
          <Link className="button secondary" to={`/decision?run=${encodeURIComponent(run.run_id)}`}>Decision summary</Link>{' '}
          <Link className="button secondary" to={`/compare?base=${encodeURIComponent(run.run_id)}`}>Compare with another run</Link>{' '}
          <Link className="button secondary" to={`/graph?run=${encodeURIComponent(run.run_id)}`}>Show on the supply graph</Link>
          {bench && <>{' '}<Link className="button secondary" to={`/compare/benchmark?run=${encodeURIComponent(run.run_id)}`}>Check against the BASE benchmark</Link></>}
        </p>
      )}
      <ErrorBanner message={error} />
      <h2>Details</h2>
      <table>
        <tbody>
          <tr><th scope="row">Dataset version</th><td><Link to={`/datasets/${encodeURIComponent(run.dataset_version_id.split('@')[0])}`}>{run.dataset_version_id}</Link></td></tr>
          <tr><th scope="row">Policy</th><td><Link to={`/policies#${encodeURIComponent(run.policy_configuration_id)}`}>{run.policy_configuration_id}</Link></td></tr>
          <tr><th scope="row">Requested</th><td>{when(run.requested_at)} by {run.requested_by}: “{run.purpose}”</td></tr>
          <tr><th scope="row">{label('weighted_shortage')}</th><td>{shortage(run.stage_1_shortage)}</td></tr>
          <tr><th scope="row">{label('stage_2_value_cost_eur')}</th><td>{money(run.stage_2_value_cost)}</td></tr>
          <tr><th scope="row">Independent validation</th><td>{validation === 'passed' ? 'passed: every quantity, value and cost re-checked by separate code'
            : validation === 'failed' ? 'FAILED: do not use this plan' : '—'}</td></tr>
          {run.benchmark_pass !== null && <tr><th scope="row">BASE benchmark</th>
            <td>{run.benchmark_pass ? 'matches the published reference' : 'differs from the published reference'}</td></tr>}
          <tr><th scope="row">How it was solved</th><td>{methodWords(run.method)}
            {run.method_classification === 'HEURISTIC' && <span className="note"> · a heuristic: good plans, checked, but the best one isn’t proven</span>}</td></tr>
          <tr><th scope="row">Solver result</th><td>Step 5a (serve customers): {solverWords(run.stage_1_status)}; overall: {solverWords(run.solver_status)}
            <span className="note" title={`${run.stage_1_status ?? '—'} / ${run.solver_status ?? '—'}`}> ({run.solver_status ?? '—'})</span></td></tr>
          {run.state !== 'SUCCEEDED' && <tr><th scope="row">Message</th><td>{run.message ?? run.progress ?? '—'}</td></tr>}
        </tbody>
      </table>

      {run.state === 'QUEUED' && <CancelForm runId={run.run_id} onDone={reload} />}

      {solve && <HowSolved s={solve} />}

      {metrics && (
        <>
          <h2>Key measures</h2>
          <ExportTable filename={`${run.run_id}_metrics`}>
          <table>
            <thead><tr><th scope="col">Measure</th><th scope="col" className="num">Value</th><th scope="col">What it means</th></tr></thead>
            <tbody>
            {([
              ['service_rate', `${(metrics.service_rate * 100).toFixed(2)}%`],
              ['served_quantity', `${metrics.served_quantity.toFixed(1)} of ${metrics.demand_quantity.toFixed(1)}`],
              ['stage_2_value_cost_eur', money(metrics.resilience_metrics.stage_2_value_cost_eur)],
              ['terminal_served_value_eur', money(metrics.terminal_served_value_eur)],
              ['closing_inventory_value_eur', money(metrics.closing_inventory_value_eur)],
              ['noncapitalised_cost_eur', money(metrics.noncapitalised_cost_eur)],
              ...Object.entries(metrics.resilience_metrics).filter(([k]) => k !== 'stage_2_value_cost_eur')
                .map(([k, v]) => [k, k.endsWith('_rate') ? `${(v * 100).toFixed(1)}%` : v.toLocaleString('en-GB', { maximumFractionDigits: 2 })]),
            ] as [string, string][]).map(([k, v]) => (
              <tr key={k}><th scope="row">{label(k)}</th><td className="num">{v}</td><td className="note">{explain(k)}</td></tr>
            ))}
          </tbody></table>
          </ExportTable>
        </>
      )}

      {bench && <><h2>BASE benchmark</h2><p>{bench.material_difference_explanation}</p></>}

      {exceptions && exceptions.exceptions.length > 0 && (
        <>
          <h2>Policy exceptions applied</h2>
          <ExportTable filename={`${run.run_id}_exceptions`}>
          <table>
            <thead><tr><th scope="col">Exception</th><th scope="col">Rule</th><th scope="col">Original → effective</th>
              <th scope="col">Approved by</th><th scope="col">Reason</th><th scope="col" className="num">Quantity it enabled</th></tr></thead>
            <tbody>{exceptions.exceptions.map((e) => (
              <tr key={e.exception_id}><td>{e.exception_id}</td><td>{e.master} {e.business_key}.{e.field}</td>
                <td>{e.original_value} → {e.effective_value}</td><td>{e.approved_by}</td><td>{e.reason}</td>
                <td className="num">{e.affected_quantity}</td></tr>
            ))}</tbody>
          </table>
          </ExportTable>
        </>
      )}

      <h2>State history</h2>
      <ExportTable filename={`${run.run_id}_state_history`}>
      <table>
        <thead><tr><th scope="col">When</th><th scope="col">From</th><th scope="col">To</th><th scope="col">Message</th></tr></thead>
        <tbody>{events.map((e, i) => (
          <tr key={i}><td>{when(e.occurred_at)}</td><td>{e.from_state ?? '—'}</td><td>{e.to_state}</td>
            <td className="note">{e.message}</td></tr>
        ))}</tbody>
      </table>
      </ExportTable>

      {evidence.length > 0 ? (
        <>
          <h2>Evidence files</h2>
          <p className="note">In {run.artifact_dir}</p>
          <ul>{evidence.map((f) => <li key={f}><code>{f}</code></li>)}</ul>
        </>
      ) : run.state === 'SUCCEEDED' && (
        <p className="banner error" role="alert">This run's evidence files are missing from {run.artifact_dir}.
          Re-run it before relying on the result.</p>
      )}
    </>
  )
}

function CancelForm({ runId, onDone }: { runId: string; onDone: () => void }) {
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    try {
      await api.post(`/runs/${encodeURIComponent(runId)}/cancel`, { reason })
      onDone()
    } catch (err) {
      setError((err as Error).message)     // e.g. the worker claimed it meanwhile
      onDone()
    }
  }

  return (
    <form onSubmit={submit}>
      <label htmlFor="reason">Cancel reason</label>
      <input id="reason" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} />{' '}
      <button className="secondary" type="submit">Cancel run</button>
      <ErrorBanner message={error} />
    </form>
  )
}

// Lead review: "explain the solver process better, what is a tie-break". The solver doesn't
// trade service against cost with one weighted sum. It answers three questions in order, and
// each answer is locked in before the next question is asked (a lexicographic objective).
const STAGE_TEXT = {
  WEIGHTED_SHORTAGE: {
    title: 'Protect service',
    question: 'How little demand can go unmet?',
    how: 'Each unit short is weighted by its service priority, so a critical part counts more than a standard one. ' +
      'The best answer is then locked: later stages may not serve less.',
  },
  REALISED_COST_PROXY: {
    title: 'Lowest total plan cost',
    question: 'Serving exactly that much, what is the cheapest plan?',
    how: 'The total plan cost is the value of the stock the plan starts with plus everything it spends over the 12 ' +
      'weeks: purchases, freight, duty, insurance, production, markup, contract set-up and storage, each counted once. ' +
      'This cost is then locked too, with only a tiny allowance.',
  },
  SURPLUS_AND_ACTIVATION_TIEBREAK: {
    title: 'Tie-break',
    question: 'Among plans that are equally good on service and cost, which is the simplest?',
    how: 'Many plans can reach the same shortage and (almost) the same cost: for example, ship 100 units in week 3 ' +
      'or in week 4 at the same price. The tie-break picks one of them on purpose instead of leaving it to chance: ' +
      'the plan with the fewest leftover units at the end of P12 and the fewest activations (contracts used, ' +
      'shipments sent, production runs started). It can never make service or cost worse.',
  },
} as const

const STATUS_TEXT: Record<string, string> = {
  optimal: 'proven best',
  feasible_time_limited: 'stopped at the time limit with a valid plan, not proven best',
  skipped_kept_stage_2: 'found nothing better in time, so the lowest-cost plan from stage 2 was kept',
  infeasible: 'no plan meets the hard constraints',
  solver_failed: 'the solver failed',
}

function stageValue(key: string, v: number | null) {
  if (v === null) return '—'
  if (key === 'WEIGHTED_SHORTAGE') return `${shortage(v)} units short (priority-weighted)`
  if (key === 'REALISED_COST_PROXY') return `${money(v)} EUR`
  return `score ${v.toFixed(1)}`
}

function HowSolved({ s }: { s: SolveStory }) {
  const lock = s.stage_2_lock_relative
  const w = s.tiebreak_weights
  return (
    <section aria-labelledby="how-h">
      <h2 id="how-h">How this plan was solved</h2>
      <p>The solver ({s.solver}) answers three questions <strong>in order</strong>. Each answer is locked in before
        the next question is asked, so a cheaper plan can never buy its saving with lost service, and the tie-break
        can never cost service or money.</p>
      <ol className="stages">
        {s.stages.map((st, i) => {
          const t = STAGE_TEXT[st.key]
          return (
            <li key={st.key}>
              <h3>Stage {i + 1}: {t.title}</h3>
              <p><strong>{t.question}</strong> {t.how}</p>
              <p className="result">
                Result: <strong>{stageValue(st.key, st.value)}</strong>
                {st.status && <> · {STATUS_TEXT[st.status] ?? st.status}</>}
                {st.seconds !== undefined && <> · {st.seconds === 0 && i === 0 && (s.iterations ?? 1) > 1
                  ? 'reused from the first pass (service does not depend on cost estimates)'
                  : `${st.seconds.toFixed(1)} s`}</>}
              </p>
              {st.gap !== undefined && st.status !== 'optimal' &&
                <p className="note">Proven within {(st.gap * 100).toFixed(2)}% of the best possible
                  {st.key === 'REALISED_COST_PROXY' ? ' estimated cost' : ' value'} for this stage (solver gap at the time limit).</p>}
              {st.key === 'REALISED_COST_PROXY' && lock !== null &&
                <p className="note">Lock for stage 3: cost may rise by at most {(lock * 100).toPrecision(2)}% of this
                  value. The figure shown is the exact cost from the value calculation, not the solver's estimate.</p>}
              {st.key === 'SURPLUS_AND_ACTIVATION_TIEBREAK' && w &&
                <p className="note">Score = {w.terminal_surplus_per_unit} × units left in stock at P12
                  + {w.per_activation} × activations. The weights are in the policy configuration, so they can be
                  changed without touching code or data (CAP-F-016).</p>}
            </li>
          )
        })}
      </ol>
      <h3>Why the stages run more than once</h3>
      <p>Insurance, duty and markup are charged on the value of the goods, and that value depends on the plan itself.
        So the solver prices them with an estimate, solves, works out the exact values of the resulting plan, updates
        the estimate and solves again: {s.iterations ?? '—'} passes. Every pass is scored on its exact cost, and the
        cheapest is kept (here pass {s.selected_iteration ?? '—'}).</p>
      {s.relative_gap !== null && s.bound !== null && s.incumbent !== null && (
        <p>Last stage gap: the tie-break score found is {s.incumbent.toFixed(1)}; the solver proved no plan can score
          below {s.bound.toFixed(1)}, a gap of {(s.relative_gap * 100).toFixed(1)}%. The gap applies to the
          tie-break only. Service and cost are already locked.</p>
      )}
      <p className="note">Method: {s.classification === 'HEURISTIC'
        ? 'a declared heuristic. Each stage is an exact MILP, but the value estimates make the whole a heuristic, so no global optimality is claimed.'
        : s.classification}{s.runtime_seconds !== null && ` Total time ${Math.round(s.runtime_seconds)} s.`}</p>
    </section>
  )
}
