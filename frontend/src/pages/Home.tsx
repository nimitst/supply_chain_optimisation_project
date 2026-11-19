import { Link } from 'react-router'
import { RunTag } from '../components'
import { money } from '../format'
import { useApi } from '../hooks'
import { outcome, runName } from '../plain'
import type { LineageSummary, Policy, RunsResponse } from '../types'

// Start here: the journey from data to decision as six steps, each with where it stands now
// and the screen that does it. The same order as capstone/docs/process_flow.md.
export default function Home() {
  const { data: datasets } = useApi<LineageSummary[]>('/datasets')
  const { data: policies } = useApi<Policy[]>('/policies')
  const { data: runs } = useApi<RunsResponse>('/runs?limit=50', 10000)
  const solved = runs?.runs.filter((r) => r.state === 'SUCCEEDED') ?? []
  const active = runs?.runs.filter((r) => r.state === 'RUNNING' || r.state === 'QUEUED') ?? []
  const published = datasets?.filter((d) => d.latest).length ?? 0

  return (
    <>
      <h1>Supply planning: start here</h1>
      <p>Plan 12 weeks of buying, shipping and production from governed data, then compare options and decide.
        Each step below opens the screen that does it.</p>
      <ol className="steps">
        <li>
          <h3>Choose or start a dataset</h3>
          <p>The business data: sites, materials, contracts, lanes, demand, costs.</p>
          <p className="note">{datasets ? `${datasets.length} datasets, ${published} published` : '…'}</p>
          <Link to="/datasets">Datasets</Link>
        </li>
        <li>
          <h3>Change the data</h3>
          <p>Edit, add or end records in a dataset's draft. Every change keeps its history and reason.</p>
          <p className="note">Contracts and Incoterms have their own checks before saving.</p>
          <Link to="/datasets">Open a dataset</Link> · <Link to="/incoterms">Incoterms</Link>
        </li>
        <li>
          <h3>Publish a version</h3>
          <p>All 25 tables are checked together and frozen as a numbered version that solves can use.</p>
          <Link to="/datasets">Publish from the dataset page</Link>
        </li>
        <li>
          <h3>Pick the planning rules</h3>
          <p>A policy sets how shortages are weighed, the tie-break and safety stock, separately from the data.</p>
          <p className="note">{policies ? `${policies.filter((p) => !p.withdrawn_at).length} policies available` : '…'}</p>
          <Link to="/policies">Policies</Link>
        </li>
        <li>
          <h3>Solve</h3>
          <p>Serve customers first, then lowest cost, then the simplest plan. About 15 minutes, in the background.</p>
          <p className="note">{active.length ? `${active.length} solving or waiting now` : `${solved.length} solved runs`}</p>
          <Link to="/runs">Solve runs</Link>
        </li>
        <li>
          <h3>Compare and decide</h3>
          <p>See what changed between two runs and why, then the recommendation, trade-offs and who must approve.</p>
          <Link to="/compare">Compare</Link> · <Link to="/decision">Decision summary</Link>
        </li>
      </ol>

      <h2>Latest runs</h2>
      {!runs ? <p className="loading">Loading…</p> : runs.runs.length === 0 ? <p>No runs yet.</p> : (
        <table>
          <thead><tr><th scope="col">What was solved</th><th scope="col">Status</th>
            <th scope="col" className="num">Total plan cost (EUR)</th><th scope="col">Outcome</th></tr></thead>
          <tbody>{runs.runs.slice(0, 5).map((r) => (
            <tr key={r.run_id}>
              <th scope="row"><Link to={`/runs/${encodeURIComponent(r.run_id)}`}>{runName(r)}</Link></th>
              <td><RunTag label={r.label} /></td>
              <td className="num">{money(r.stage_2_value_cost)}</td>
              <td className="note">{outcome(r)}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
      <p className="note">New to the terms? The <Link to="/glossary">Glossary</Link> explains every measure and word used here.</p>
    </>
  )
}
