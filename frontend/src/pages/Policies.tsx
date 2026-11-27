import { Link } from 'react-router'
import { query } from '../api'
import { ErrorBanner, ExportTable } from '../components'
import { human, when } from '../format'
import { useApi } from '../hooks'
import type { Policy } from '../types'

// Policy configurations (CAP-F-014, F-015..F-017). Lead review (23 Nov): "the policies page is
// not clear". The old page showed one card per policy, so the reader had to compare cards by eye
// and decode spec section numbers (5a, 5c). Now: every policy is DEFAULT plus a change, so the page
// leads with what each one changes, then lays the settings side by side with the changes marked,
// using the same step names as the run page (Protect service / Lowest total plan cost / Tie-break).
// History, exceptions and the stored JSON stay below for anyone who needs them.

const BASELINE = 'DEFAULT'

const pct = (v: number) => (v < 1e-4 ? 'None (only rounding)' : `Up to ${(v * 100).toFixed(2)}%`)
const named = (id: string, names: Record<string, string>) => (names[id] ? `${names[id]} (${id})` : id)

// One row per setting: its plain name, what it does to the plan, and its value for a policy as text
// (text, so two policies can be compared and the CSV export matches the screen).
const SETTINGS: { name: string; what: string; value: (p: Policy) => string }[] = [
  {
    name: 'Which shortages are avoided first',
    what: 'Step 1, Protect service: when not all demand can be met, which customers are served first.',
    value: (p) => {
      const w = p.content.objective.shortage_weights
      const base = w.basis === 'SERVICE_WEIGHT_X_PLANT_PRIORITY'
        ? "Customer's service weight × plant priority: higher-priority plants are served first"
        : "Customer's service weight only"
      const o = Object.entries(w.priority_class_override ?? {})
      return o.length ? `${base}; priority classes set to ${o.map(([k, v]) => `${k.toLowerCase()} ${v}`).join(', ')}` : base
    },
  },
  {
    name: 'Extra cost allowed in the tie-break',
    what: 'Step 3, Tie-break: how much more than the lowest cost (step 2) a simpler plan may cost.',
    value: (p) => `${pct(p.content.objective.stage_2_lock_relative)} above the lowest cost`,
  },
  {
    name: 'What the tie-break prefers',
    what: 'Step 3, Tie-break: among equally good plans, it picks the one that scores lowest on these.',
    value: (p) => {
      const t = p.content.objective.tiebreak_weights
      return `Less stock left at the end (weight ${t.terminal_surplus_per_unit}); fewer contracts, shipments and production runs (weight ${t.per_activation})`
    },
  },
  {
    name: 'Safety stock the plan must hold',
    what: 'Required minimums are always held. Target levels are held only where the policy says so.',
    value: (p) => {
      const r = p.content.resilience ?? {}
      const enforce = r.enforce_safety_stock ?? ['HARD']
      if (!enforce.includes('SOFT')) return 'Required minimums only'
      const pools = r.soft_safety_stock_pools ?? []
      const where = pools.length
        ? pools.map((pool) => pool.split('/').map((id) => named(id, p.names)).join(' · ')).join('; ')
        : 'every site and material'
      return `Required minimums, plus target levels from ${r.soft_safety_stock_from_period ?? 'P01'} at: ${where}`
    },
  },
  {
    name: 'Safety stock levels',
    what: 'A multiplier on every safety stock level in the dataset.',
    value: (p) => {
      const m = p.content.resilience?.safety_stock_multiplier ?? 1
      return m === 1 ? 'As in the dataset' : `${m} × the dataset's levels`
    },
  },
  {
    name: 'Exceptions to the data',
    what: 'Approved overrides of one value in the dataset, for this policy only. Each needs a second person to approve.',
    value: (p) => p.content.exceptions.length === 0 ? 'None'
      : p.content.exceptions.map((e) =>
          `${human(named(e.business_key, p.names))}: ${human(e.field).toLowerCase()} ${String(e.original_value ?? '—')} → ${String(e.effective_value ?? '—')}`).join('; '),
  },
]

export default function Policies() {
  const { data, error } = useApi<Policy[]>('/policies')
  // The API sends every version, newest first within a name; the comparison uses the newest available one.
  const current = (data ?? []).filter((p, i, all) =>
    !p.withdrawn_at && all.findIndex((q) => q.name === p.name && !q.withdrawn_at) === i)
  const base = current.find((p) => p.name === BASELINE)
  const ordered = base ? [base, ...current.filter((p) => p !== base)] : current
  const older = (data ?? []).filter((p) => !ordered.includes(p))

  return (
    <>
      <h1>Policies</h1>
      <p>A policy is the set of planning rules used for a solve, as opposed to the business data. You choose a dataset
        and a policy separately for every solve, so a change in the plan can always be traced to one or the other.</p>
      <p>{BASELINE} reproduces the BASE benchmark. Every other policy is {BASELINE} with one deliberate change, shown
        below. Policies are never edited: a change creates a new version, and the old one stays so its runs can be checked.</p>
      <ErrorBanner message={error} />
      {!data && !error && <p className="loading">Loading policies…</p>}
      {data?.length === 0 && <p>No policies yet.</p>}

      {ordered.length > 0 && <>
        <h2>Which policy to use</h2>
        <ExportTable filename="policies_overview">
          <table>
            <thead><tr><th scope="col">Policy</th><th scope="col">What it changes from {BASELINE}</th>
              <th scope="col">Use it to</th><th scope="col"><span className="sr-only">Action</span></th></tr></thead>
            <tbody>{ordered.map((p) => (
              <tr key={p.policy_configuration_id}>
                <th scope="row"><a href={`#${p.policy_configuration_id}`}>{p.name}</a>
                  <span className="subtle-id">version {p.version_number}</span></th>
                <td>{p === base ? 'Nothing: this is the starting point.' : <Changes p={p} base={base} />}</td>
                <td>{purpose(p, base)}</td>
                <td><Link to={`/runs${query({ policy: p.policy_configuration_id })}`}>Solve with it</Link></td>
              </tr>))}</tbody>
          </table>
        </ExportTable>

        <h2>All settings side by side</h2>
        <p className="note">A <span className="differs-key">marked</span> cell differs from {BASELINE}.</p>
        <ExportTable filename="policies_settings">
          <table className="policy-grid">
            <thead><tr><th scope="col">Setting</th>
              {ordered.map((p) => <th scope="col" key={p.policy_configuration_id}>{p.name}</th>)}</tr></thead>
            <tbody>{SETTINGS.map((s) => (
              <tr key={s.name}>
                <th scope="row">{s.name}<br /><span className="note">{s.what}</span></th>
                {ordered.map((p) => {
                  const differs = base && p !== base && s.value(p) !== s.value(base)
                  return <td key={p.policy_configuration_id} className={differs ? 'differs' : undefined}>
                    {s.value(p)}{differs && <span className="sr-only"> (differs from {BASELINE})</span>}</td>
                })}
              </tr>))}</tbody>
          </table>
        </ExportTable>
      </>}

      {ordered.length > 0 && <h2>Details</h2>}
      {ordered.map((p) => <PolicyDetails key={p.policy_configuration_id} p={p} />)}

      {older.length > 0 && <>
        <h2>Older and withdrawn versions</h2>
        <p className="note">Kept so that runs which used them can still be checked. Use the newest version above for a new
          solve; a withdrawn version can't be chosen at all.</p>
        {older.map((p) => <PolicyDetails key={p.policy_configuration_id} p={p} older />)}
      </>}

      <p className="note">Only a policy owner can create a policy version (from the command line). An exception to the data
        also needs approval from a second person, so nobody can approve their own exception.</p>
    </>
  )
}

function Changes({ p, base }: { p: Policy; base?: Policy }) {
  if (!base) return <>—</>
  const diff = SETTINGS.filter((s) => s.value(p) !== s.value(base))
  if (diff.length === 0) return <>No setting differs.</>
  return <ul className="tight">{diff.map((s) => <li key={s.name}><strong>{s.name}:</strong> {s.value(p)}</li>)}</ul>
}

// What a planner would choose the policy for, from what it changes (not from its stored description,
// which uses requirement codes and record IDs).
function purpose(p: Policy, base?: Policy): string {
  if (p === base) return 'Plan normally, and reproduce the BASE benchmark.'
  const out: string[] = []
  if (p.content.objective.shortage_weights.basis === 'SERVICE_WEIGHT_X_PLANT_PRIORITY')
    out.push('Decide which plants go short first when supply is tight.')
  if (p.content.resilience?.enforce_safety_stock?.includes('SOFT'))
    out.push('Hold a protective buffer against a future disruption, and see what it costs.')
  if (p.content.exceptions.length)
    out.push('Test an approved exception to a supplier rule, without changing the dataset.')
  return out.join(' ') || 'See its description below.'
}

function PolicyDetails({ p, older = false }: { p: Policy; older?: boolean }) {
  const { exceptions } = p.content
  return (
    <details className="card" id={p.policy_configuration_id}>
      <summary><strong>{p.name}</strong> version {p.version_number}{' '}
        {p.withdrawn_at ? <span className="tag warn">Withdrawn</span>
          : older ? <span className="tag neutral">Older version</span> : <span className="tag good">Current</span>}
        <span className="subtle-id">{p.policy_configuration_id}</span></summary>
      {p.content.description && <p>{p.content.description}</p>}
      <p className="note">Created {when(p.created_at)} by {p.created_by}: {p.reason}
        {p.parent_id && <> · new version of {p.parent_id}</>}
        {p.withdrawn_at && <> · withdrawn {when(p.withdrawn_at)}: {p.withdrawal_reason}</>}</p>

      {exceptions.length > 0 && <>
        <h3>Approved exceptions ({exceptions.length})</h3>
        <ExportTable filename={`${p.policy_configuration_id}_exceptions`}>
          <table>
            <thead><tr><th scope="col">Exception</th><th scope="col">Applies to</th><th scope="col">Setting</th>
              <th scope="col">In the data</th><th scope="col">Used instead</th><th scope="col">Reason</th><th scope="col">Approved by</th></tr></thead>
            <tbody>{exceptions.map((e) => (
              <tr key={e.exception_id}>
                <th scope="row">{e.exception_id}</th>
                <td>{human(e.master)}: {named(e.business_key, p.names)}</td>
                <td>{human(e.field)}</td><td>{String(e.original_value ?? '—')}</td><td>{String(e.effective_value ?? '—')}</td>
                <td>{e.reason}</td><td>{e.approved_by}</td>
              </tr>
            ))}</tbody>
          </table>
        </ExportTable>
      </>}
      <p className="note">Content hash <code>{p.content_hash.slice(0, 12)}…</code>: every run records it, so you can check
        which exact settings a run used.</p>
      <details><summary>All settings as stored (JSON)</summary><pre>{JSON.stringify(p.content, null, 2)}</pre></details>
    </details>
  )
}
