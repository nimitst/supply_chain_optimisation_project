import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { api } from '../api'
import { ErrorBanner, RunTag } from '../components'
import { money, shortage, when } from '../format'
import { useApi } from '../hooks'
import { FINAL_STATES, type RunDetail as Detail } from '../types'

// One run: its pinned inputs, outcome, metrics, exceptions, state history and evidence files.
// Polls every 5 seconds until the run reaches a final state.
export default function RunDetail() {
  const runId = useParams().runId ?? ''
  const path = `/runs/${encodeURIComponent(runId)}`
  const [finishedRun, setFinishedRun] = useState('')        // polling stops once this run is final
  const { data, error, reload } = useApi<Detail>(path, finishedRun === runId ? 0 : 5000)
  const final = data?.run.run_id === runId && FINAL_STATES.includes(data.run.state)
  if (final && finishedRun !== runId) setFinishedRun(runId)

  if (!data) return error ? <ErrorBanner message={error} /> : <p className="loading">Loading {runId}…</p>
  const { run, metrics, bench, exceptions, events, evidence } = data
  const validation = run.validation_pass ? 'passed' : run.validation_pass === false ? 'failed' : '—'

  return (
    <>
      <p><Link to="/runs">Solve runs</Link> › {run.run_id}</p>
      <h1>{run.run_id}</h1>
      <p>
        <RunTag label={run.label} />{' '}
        {run.freshness && run.freshness !== 'CURRENT' && <span className="note">{run.freshness}</span>}
        {!final && <span className="note"> · updates every 5 seconds</span>}
      </p>
      <ErrorBanner message={error} />
      <table>
        <tbody>
          <tr><th scope="row">Dataset version</th><td>{run.dataset_version_id}</td></tr>
          <tr><th scope="row">Policy configuration</th><td>{run.policy_configuration_id}</td></tr>
          <tr><th scope="row">Method</th><td><code>{JSON.stringify(run.method)}</code> · {run.method_classification ?? ''}</td></tr>
          <tr><th scope="row">Requested</th><td>{when(run.requested_at)} by {run.requested_by} — {run.purpose}</td></tr>
          <tr><th scope="row">Solver status</th><td>{run.solver_status ?? '—'}; stage 1: {run.stage_1_status ?? 'not recorded'}</td></tr>
          <tr><th scope="row">Weighted shortage</th><td>{shortage(run.stage_1_shortage)}</td></tr>
          <tr><th scope="row">Stage 2 (EUR)</th><td>{money(run.stage_2_value_cost)}</td></tr>
          <tr><th scope="row">Independent validation</th><td>{validation}</td></tr>
          {run.benchmark_pass !== null && <tr><th scope="row">BASE benchmark</th>
            <td>{run.benchmark_pass ? 'passed' : 'failed'}</td></tr>}
          <tr><th scope="row">Outcome</th><td>{run.message ?? run.progress ?? '—'}</td></tr>
        </tbody>
      </table>

      {run.state === 'QUEUED' && <CancelForm runId={run.run_id} onDone={reload} />}
      {run.state === 'SUCCEEDED' && (
        <p>
          <Link to={`/compare?base=${encodeURIComponent(run.run_id)}`}>Compare with another run</Link>
          {bench && <> · <Link to={`/compare/benchmark?run=${encodeURIComponent(run.run_id)}`}>Compare with the
            published BASE benchmark</Link></>}
          {' · '}<Link to={`/graph?run=${encodeURIComponent(run.run_id)}`}>Show its flows on the supply graph</Link>
        </p>
      )}

      {metrics && (
        <>
          <h2>Metrics</h2>
          <table><tbody>
            <tr><th scope="row">Service rate</th><td>{(metrics.service_rate * 100).toFixed(2)}%</td></tr>
            <tr><th scope="row">Served / demand</th><td>{metrics.served_quantity.toFixed(1)} / {metrics.demand_quantity.toFixed(1)}</td></tr>
            <tr><th scope="row">Served value (EUR)</th><td>{money(metrics.terminal_served_value_eur)}</td></tr>
            <tr><th scope="row">Closing inventory value (EUR)</th><td>{money(metrics.closing_inventory_value_eur)}</td></tr>
            <tr><th scope="row">Non-capitalised cost (EUR)</th><td>{money(metrics.noncapitalised_cost_eur)}</td></tr>
            {Object.entries(metrics.resilience_metrics).map(([k, v]) => (
              <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>
            ))}
          </tbody></table>
        </>
      )}

      {bench && <><h2>BASE benchmark</h2><p>{bench.material_difference_explanation}</p></>}

      {exceptions && exceptions.exceptions.length > 0 && (
        <>
          <h2>Policy exceptions applied</h2>
          <table>
            <thead><tr><th scope="col">Exception</th><th scope="col">Rule</th><th scope="col">Original → effective</th>
              <th scope="col">Approved by</th><th scope="col">Reason</th><th scope="col" className="num">Quantity it enabled</th></tr></thead>
            <tbody>{exceptions.exceptions.map((e) => (
              <tr key={e.exception_id}><td>{e.exception_id}</td><td>{e.master} {e.business_key}.{e.field}</td>
                <td>{e.original_value} → {e.effective_value}</td><td>{e.approved_by}</td><td>{e.reason}</td>
                <td className="num">{e.affected_quantity}</td></tr>
            ))}</tbody>
          </table>
        </>
      )}

      <h2>State history</h2>
      <table>
        <thead><tr><th scope="col">When</th><th scope="col">From</th><th scope="col">To</th><th scope="col">Message</th></tr></thead>
        <tbody>{events.map((e, i) => (
          <tr key={i}><td>{when(e.occurred_at)}</td><td>{e.from_state ?? '—'}</td><td>{e.to_state}</td>
            <td className="note">{e.message}</td></tr>
        ))}</tbody>
      </table>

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
