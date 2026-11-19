import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api } from '../api'
import { ErrorBanner, ExportTable, RunTag } from '../components'
import { money, shortage, when } from '../format'
import { useApi } from '../hooks'
import { useSession } from '../session'
import { outcome } from '../plain'
import type { Run, RunsResponse } from '../types'

// Solve runs (CAP-F-018, F-025, N-005): queue a solve on a published dataset version and a
// policy; the worker solves it in the background. The list refreshes every 5 seconds, like
// the server page, so runs queued elsewhere appear too.
export default function Runs() {
  const { data, error, reload } = useApi<RunsResponse>('/runs?limit=50', 5000)

  return (
    <>
      <h1>Solve runs</h1>
      {data && <Launch choices={data.can_solve} onQueued={reload} />}
      <h2>Runs</h2>
      <ErrorBanner message={error} />
      {!data ? !error && <p className="loading">Loading runs…</p> : <RunTable runs={data.runs} />}
    </>
  )
}

function Launch({ choices, onQueued }: { choices: RunsResponse['can_solve']; onQueued: () => void }) {
  const { me } = useSession()
  // "Solve" on a dataset version opens this page with ?dataset=<version> already chosen
  const [params] = useSearchParams()
  const wanted = params.get('dataset') ?? ''
  const [version, setVersion] = useState(choices.dataset_versions.includes(wanted) ? wanted : choices.dataset_versions[0] ?? '')
  const wantedPolicy = params.get('policy') ?? ''
  const [policy, setPolicy] = useState(choices.policies.includes(wantedPolicy) ? wantedPolicy : choices.policies[0] ?? '')
  const [purpose, setPurpose] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ ok?: Run; error?: string }>({})

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    try {
      const run = await api.post<Run>('/runs', { version_id: version, policy_id: policy, purpose })
      setResult({ ok: run })
      setPurpose('')
      onQueued()
    } catch (err) {
      setResult({ error: (err as Error).message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit}>
      <fieldset>
        <legend>Launch a solve</legend>
        <p className="note">Choose the data (a published dataset version) and the planning rules (a policy) separately, so
          a difference between two runs can be traced to one of them.</p>
        <label htmlFor="version">Published dataset version</label>
        <select id="version" value={version} onChange={(e) => setVersion(e.target.value)} required>
          {choices.dataset_versions.map((v) => <option key={v}>{v}</option>)}
        </select>
        <label htmlFor="policy">Policy (<Link to="/policies">what each one does</Link>)</label>
        <select id="policy" value={policy} onChange={(e) => setPolicy(e.target.value)} required>
          {choices.policies.map((p) => <option key={p}>{p}</option>)}
        </select>
        <label htmlFor="purpose">Purpose (required): why you are solving this</label>
        <input id="purpose" value={purpose} onChange={(e) => setPurpose(e.target.value)} required minLength={3} size={60} />
        <p className="note">
          The solve runs in the background: usually about 15 minutes, longer if other solves are running. You can
          keep working; this list updates by itself. Needs the PLANNER role
          {me && !me.roles.includes('PLANNER') && ', which you don\'t have, so the solve will be refused'}.
        </p>
        <button type="submit" disabled={busy}>{busy ? 'Queuing…' : 'Queue solve'}</button>
      </fieldset>
      <div aria-live="polite">
        {result.ok && <p className="banner ok">Queued: <Link to={`/runs/${encodeURIComponent(result.ok.run_id)}`}>
          {result.ok.dataset_version_id} with {result.ok.policy_configuration_id}</Link>. Open it to follow its progress. An
          identical run already waiting or running is reused, never duplicated.</p>}
        {result.error && <p className="banner error" role="alert">{result.error}</p>}
      </div>
    </form>
  )
}

function RunTable({ runs }: { runs: Run[] }) {
  return (
    <ExportTable filename="solve_runs">
    <table>
      <caption className="note" style={{ textAlign: 'left' }}>
        Refreshes every 5 seconds. Hover over a status for its exact meaning.
      </caption>
      <thead>
        <tr>
          <th scope="col">What was solved</th><th scope="col">Status</th>
          <th scope="col" className="num">Unmet demand (priority-weighted)</th>
          <th scope="col" className="num">Total plan cost (EUR)</th><th scope="col">Outcome</th>
        </tr>
      </thead>
      <tbody>
        {runs.length === 0 && <tr><td colSpan={5}>No runs yet.</td></tr>}
        {runs.map((r) => (
          <tr key={r.run_id}>
            <td><Link className="run-name" to={`/runs/${encodeURIComponent(r.run_id)}`}>
              {r.dataset_version_id} with {r.policy_configuration_id}</Link><br />
              <span className="note">by {r.requested_by}, {when(r.requested_at)}{r.purpose && `: “${r.purpose}”`}</span>
              <span className="subtle-id">{r.run_id}</span></td>
            <td><RunTag label={r.label} /></td>
            <td className="num">{shortage(r.stage_1_shortage)}</td>
            <td className="num">{money(r.stage_2_value_cost)}</td>
            {/* first line only: a failure's traceback is on the run's own page */}
            <td className="note">{outcome(r)}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </ExportTable>
  )
}
