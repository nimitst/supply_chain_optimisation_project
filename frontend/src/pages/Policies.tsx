import { Link } from 'react-router'
import { query } from '../api'
import { ErrorBanner, ExportTable } from '../components'
import { human, when } from '../format'
import { useApi } from '../hooks'
import type { Policy } from '../types'

// Policy configurations (CAP-F-014, F-015..F-017), moved from the server page. A policy is
// chosen separately from the dataset version for every solve, and is immutable: a change is a
// new version, created by a POLICY_OWNER (command line; approval exceptions need a second
// person). This screen says in plain words what each setting does to the plan.

const pct = (v: number) => (v === 0 ? 'none' : v < 1e-4 ? 'none (only rounding)' : `${(v * 100).toFixed(2)}%`)

function nameOf(id: string, names: Record<string, string>) {
  return names[id] ? <>{names[id]} <span className="note">({id})</span></> : <>{id}</>
}

export default function Policies() {
  const { data, error } = useApi<Policy[]>('/policies')
  return (
    <>
      <h1>Policies</h1>
      <p>A policy holds the planning rules that are <strong>not</strong> business data: how shortages are weighed, how
        the tie-break chooses among equally good plans, when safety stock is enforced, and approved exceptions. Each
        solve uses one published dataset version and one policy, chosen separately, so a change in the plan can be
        traced to the data or to the policy. Policies can't be edited: a change is a new version.</p>
      <p className="note">New policy versions are created by a POLICY_OWNER from the command line; an exception also needs a
        second person's approval.</p>
      <ErrorBanner message={error} />
      {data?.length === 0 && <p>No policies yet.</p>}
      {data?.map((p) => <PolicyCard key={p.policy_configuration_id} p={p} />)}
      {!data && !error && <p className="loading">Loading policies…</p>}
    </>
  )
}

function PolicyCard({ p }: { p: Policy }) {
  const { objective: o, resilience: r = {}, exceptions } = p.content
  const overrides = Object.entries(o.shortage_weights.priority_class_override ?? {})
  const pools = r.soft_safety_stock_pools ?? []
  return (
    <section className="card" id={p.policy_configuration_id}>
      <h2>{p.policy_configuration_id}{' '}
        {p.withdrawn_at ? <span className="tag warn">WITHDRAWN</span> : <span className="tag good">AVAILABLE</span>}</h2>
      {p.content.description && <p>{p.content.description}</p>}
      <p className="note">Created {when(p.created_at)} by {p.created_by}: {p.reason}
        {p.parent_id && <> · changed from {p.parent_id}</>}
        {p.withdrawn_at && <> · withdrawn: {p.withdrawal_reason}</>}</p>

      <table><tbody>
        <tr><th scope="row">5a · How shortages are weighed</th>
          <td>{o.shortage_weights.basis === 'SERVICE_WEIGHT_X_PLANT_PRIORITY'
            ? "each customer's service weight × the plant's priority"
            : "each customer's service weight"}
            {overrides.length > 0 && <>; priority classes set to {overrides.map(([k, v]) => `${k.toLowerCase()} ${v}`).join(', ')}</>}</td></tr>
        <tr><th scope="row">5c · Extra cost the tie-break may spend</th>
          <td>{pct(o.stage_2_lock_relative)} above the lowest total cost</td></tr>
        <tr><th scope="row">5c · Tie-break weights</th>
          <td>{o.tiebreak_weights.terminal_surplus_per_unit} per unit of stock left at the end;{' '}
            {o.tiebreak_weights.per_activation} per contract, shipment or production run used</td></tr>
        <tr><th scope="row">Safety stock enforced</th>
          <td>{(r.enforce_safety_stock ?? ['HARD']).join(' and ')}
            {r.enforce_safety_stock?.includes('SOFT') && <> (soft targets from {r.soft_safety_stock_from_period ?? 'the start'}
              {pools.length > 0 ? `, at ${pools.length} chosen place${pools.length !== 1 ? 's' : ''} only` : ', everywhere'})</>}
            {r.safety_stock_multiplier !== undefined && r.safety_stock_multiplier !== 1 && <>; targets × {r.safety_stock_multiplier}</>}</td></tr>
        {pools.length > 0 && <tr><th scope="row">Soft safety stock at</th>
          <td><ul>{pools.map((pool) => {
            const [site, mat] = pool.split('/')
            return <li key={pool}>{nameOf(site, p.names)} · {nameOf(mat, p.names)}</li>
          })}</ul></td></tr>}
        <tr><th scope="row">Fingerprint</th><td><code>{p.content_hash.slice(0, 12)}…</code></td></tr>
      </tbody></table>

      <h3>Approved exceptions ({exceptions.length})</h3>
      {exceptions.length === 0 ? <p className="note">None: every approval and contract applies as recorded in the data.</p> : (
        <ExportTable filename={`${p.policy_configuration_id}_exceptions`}>
          <table>
            <thead><tr><th scope="col">Exception</th><th scope="col">Applies to</th><th scope="col">Setting</th>
              <th scope="col">In the data</th><th scope="col">Used instead</th><th scope="col">Reason</th><th scope="col">Approved by</th></tr></thead>
            <tbody>{exceptions.map((e) => (
              <tr key={e.exception_id}>
                <th scope="row">{e.exception_id}</th>
                <td>{human(e.master)}: {nameOf(e.business_key, p.names)}</td>
                <td>{human(e.field)}</td><td>{String(e.original_value ?? '—')}</td><td>{String(e.effective_value ?? '—')}</td>
                <td>{e.reason}</td><td>{e.approved_by}</td>
              </tr>
            ))}</tbody>
          </table>
        </ExportTable>
      )}
      <p>{!p.withdrawn_at && <Link to={`/runs${query({ policy: p.policy_configuration_id })}`}>Solve with this policy</Link>}</p>
      <details><summary>All settings as stored</summary><pre>{JSON.stringify(p.content, null, 2)}</pre></details>
    </section>
  )
}
