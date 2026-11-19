import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { api, query } from '../api'
import { ErrorBanner, ExportTable } from '../components'
import { money, when } from '../format'
import { useApi } from '../hooks'
import { useSession } from '../session'
import type {
  ContractRow, IncotermContent, IncotermDetail, IncotermImpact, IncotermsResponse, IncotermState, Lineage,
  Responsibility,
} from '../types'

// Incoterm screens (CAP-F-007..F-010, D-013). Every rule of a dataset lineage, current and
// historical, with its responsibility fields, risk-transfer stage, state and the contracts using
// it. Changes go into the lineage's draft through the same versioned records as every other
// master, so authority, history and referential checks are the server's, not the screen's.
// Before saving, the impact preview shows which contracts and cost responsibilities move and
// whether validation would refuse the change; after publishing and solving, the rule's page
// shows what the change did to the plan.

const DISCLAIMER = 'This capstone Incoterm abstraction is not legal guidance.'
const OWNER = 'COMMERCIAL_DATA_OWNER'
const COSTS = ['FREIGHT', 'FIXED_SHIPMENT', 'INSURANCE', 'DUTY']

const pays = (v: boolean) => (v ? 'Buyer' : 'Seller')
const enc = encodeURIComponent

function StateTag({ state }: { state: IncotermState }) {
  const kind = state === 'ACTIVE' ? 'good' : state === 'RETIRED' ? 'neutral' : 'warn'
  return <span className={`tag ${kind}`}>{state}</span>
}

function useLineage() {
  const [params, setParams] = useSearchParams()
  const { data: lineages, error } = useApi<Lineage[]>('/datasets')
  const lineage = params.get('lineage') ?? lineages?.find((l) => l.lineage_id === 'BASE')?.lineage_id ?? lineages?.[0]?.lineage_id ?? ''
  return { lineage, lineages, error, choose: (l: string) => setParams(query({ lineage: l })) }
}

// =============================================================================
// List
// =============================================================================
export function IncotermList() {
  const { lineage, lineages, error: lineageError, choose } = useLineage()
  const { me } = useSession()
  const { data, error } = useApi<IncotermsResponse>(lineage ? `/datasets/${enc(lineage)}/incoterms` : null)

  return (
    <>
      <h1>Incoterms</h1>
      <p>Simplified Incoterm rules: who pays each leg of a shipment and where risk passes to the buyer. A contract
        can only be used while both it and its Incoterm are active. <span className="note">{DISCLAIMER}</span></p>
      <ErrorBanner message={lineageError || error} />
      {lineages && (
        <div className="graph-controls">
          <div>
            <label htmlFor="lineage">Dataset</label>
            <select id="lineage" value={lineage} onChange={(e) => choose(e.target.value)}>
              {lineages.map((l) => <option key={l.lineage_id} value={l.lineage_id}>
                {l.lineage_id} (current draft{l.latest ? `; latest published ${l.latest}` : ''})</option>)}
            </select>
          </div>
          <div className="actions">
            <Link to={`/incoterms/new${query({ lineage })}`} className="button">New Incoterm</Link>
          </div>
        </div>
      )}
      {me && !me.roles.includes(OWNER) &&
        <p className="note">You can look, but changes need the {OWNER} role, which you don't have.</p>}
      {data && (
        <ExportTable filename={`${lineage}_incoterms`}>
          <table>
            <caption className="note" style={{ textAlign: 'left' }}>
              Every rule in the {lineage} draft, retired ones included. “Buyer” means the buyer pays that leg.
            </caption>
            <thead><tr>
              <th scope="col">Code</th><th scope="col">Description</th>
              {data.responsibilities.map((r) => <th key={r.field} scope="col">{r.label.split(' (')[0]}</th>)}
              <th scope="col">Risk passes at</th><th scope="col">State</th>
              <th scope="col" className="num">Contracts (active / inactive)</th><th scope="col" className="num">Versions</th>
            </tr></thead>
            <tbody>{data.incoterms.map((i) => (
              <tr key={i.code}>
                <th scope="row"><Link to={`/incoterms/${enc(lineage)}/${enc(i.code)}`}>{i.code}</Link></th>
                <td>{i.content.description}</td>
                {data.responsibilities.map((r) => <td key={r.field}>{pays(Boolean(i.content[r.field]))}</td>)}
                <td>{i.content.risk_transfer_stage.replace(/_/g, ' ').toLowerCase()}</td>
                <td><StateTag state={i.state} />{i.draft_change && <> <span className="tag warn">draft change</span></>}</td>
                <td className="num">{i.active_contracts} / {i.inactive_contracts}</td>
                <td className="num">{i.versions}</td>
              </tr>
            ))}</tbody>
          </table>
        </ExportTable>
      )}
      {lineage && !data && !error && <p className="loading">Loading Incoterms…</p>}
    </>
  )
}

// =============================================================================
// One rule
// =============================================================================
export function IncotermPage() {
  const { lineage = '', code = '' } = useParams()
  const path = `/datasets/${enc(lineage)}/incoterms/${enc(code)}`
  const { data, error, reload } = useApi<IncotermDetail>(path)
  const [mode, setMode] = useState<'' | 'edit' | 'retire' | 'end'>('')
  const [done, setDone] = useState('')

  if (!data) return error ? <ErrorBanner message={error} /> : <p className="loading">Loading {code}…</p>
  const c = data.current?.content ?? data.history[data.history.length - 1]?.content
  const finished = (message: string) => { setMode(''); setDone(message); reload() }

  return (
    <>
      <p><Link to={`/incoterms${query({ lineage })}`}>Incoterms</Link> › {lineage} › {code}</p>
      <h1>{code} <StateTag state={data.state} /></h1>
      <div aria-live="polite">{done && <p className="banner ok">{done}</p>}</div>
      {c && (
        <table><tbody>
          <tr><th scope="row">Description</th><td>{c.description}</td></tr>
          {data.responsibilities.map((r) => (
            <tr key={r.field}><th scope="row">{r.label}</th>
              <td>{pays(Boolean(c[r.field]))} pays{r.note && <span className="note"> · {r.note}</span>}</td></tr>
          ))}
          <tr><th scope="row">Risk passes to the buyer at</th><td>{c.risk_transfer_stage}</td></tr>
          <tr><th scope="row">Available for contracts</th><td>{c.active_flag ? 'yes (active)' : 'no (inactive)'}</td></tr>
          {data.current && <tr><th scope="row">Valid</th><td>from {when(data.current.effective.lower).slice(0, 10)}
            {data.current.effective.upper ? ` to ${when(data.current.effective.upper).slice(0, 10)} (exclusive)` : ', open-ended'}</td></tr>}
          <tr><th scope="row">Disclaimer</th><td className="note">{c.legal_disclaimer}</td></tr>
        </tbody></table>
      )}

      {data.current && (
        <p className="actions-row">
          <button type="button" onClick={() => setMode('edit')}>Revise</button>{' '}
          <button type="button" className="secondary" onClick={() => setMode('end')}>End-date</button>{' '}
          <button type="button" className="secondary" onClick={() => setMode('retire')}>Retire</button>
        </p>
      )}
      {mode === 'edit' && data.current &&
        <Editor lineage={lineage} current={data.current} responsibilities={data.responsibilities}
                onCancel={() => setMode('')} onSaved={() => finished(`Saved a new version of ${code} into the ${lineage} draft. Publish the draft to use it in a solve.`)} />}
      {mode === 'retire' && data.current &&
        <ReasonForm title={`Retire ${code}`} note="Retired rules disappear from current data but keep their full history. The server refuses this while any contract still refers to the rule."
                    action="Retire" onCancel={() => setMode('')}
                    submit={(reason) => api.post(`/datasets/${enc(lineage)}/masters/incoterm_rules/records/${enc(code)}/retire`,
                      { expected_version_id: data.current!.record_version_id, reason })}
                    onDone={() => finished(`${code} retired in the ${lineage} draft; its history is kept.`)} />}
      {mode === 'end' && data.current &&
        <ReasonForm title={`End-date ${code}`} note="The rule stops being valid on this date (exclusive). Earlier weeks keep it."
                    action="End-date" withDate onCancel={() => setMode('')}
                    submit={(reason, date) => api.post(`/datasets/${enc(lineage)}/masters/incoterm_rules/records/${enc(code)}/end-date`,
                      { expected_version_id: data.current!.record_version_id, effective_to: date, reason })}
                    onDone={() => finished(`${code} end-dated in the ${lineage} draft.`)} />}

      {data.draft_changes.length > 0 && <DraftChanges lineage={lineage} rows={data.draft_changes} onPublished={finished} />}

      <h2>Contracts using {code}</h2>
      <Contracts rows={data.contracts} costRun={data.cost_run} filename={`${lineage}_${code}_contracts`} />

      <h2>Effect on the plan after solving</h2>
      <Effects data={data} />

      <h2>History</h2>
      <p className="note">Every version ever recorded. Nothing is overwritten or deleted: a change adds a version and
        closes the one it replaces.</p>
      <ExportTable filename={`${lineage}_${code}_history`}>
        <table>
          <thead><tr><th scope="col">Recorded</th><th scope="col">Valid</th><th scope="col">Content</th>
            <th scope="col">By, reason</th><th scope="col">Status</th><th scope="col">In published versions</th></tr></thead>
          <tbody>{[...data.history].reverse().map((v) => (
            <tr key={v.record_version_id}>
              <td>{when(v.recorded_at)}</td>
              <td>{when(v.effective.lower).slice(0, 10)} → {v.effective.upper ? when(v.effective.upper).slice(0, 10) : 'open'}</td>
              <td className="note">{v.content.active_flag ? 'active' : 'inactive'}; buyer pays:{' '}
                {data.responsibilities.filter((r) => v.content[r.field]).map((r) => r.label.split(' (')[0].toLowerCase()).join(', ') || 'nothing'};
                {' '}risk {v.content.risk_transfer_stage}</td>
              <td>{v.actor_id}: {v.change_reason}</td>
              <td>{!v.active_flag ? 'retired' : v.superseded_at ? `replaced ${when(v.superseded_at)}` : 'current'}</td>
              <td>{v.published_in.join(', ') || '—'}</td>
            </tr>
          ))}</tbody>
        </table>
      </ExportTable>
    </>
  )
}

function Contracts({ rows, costRun, filename }: { rows: ContractRow[]; costRun: string | null; filename: string }) {
  if (rows.length === 0) return <p>No contract uses this rule.</p>
  return (
    <>
      <p className="note">{costRun
        ? <>Costs: what the latest run of the latest published version, <Link to={`/runs/${enc(costRun)}`}>{costRun}</Link>,
          charged on each contract's shipments for the legs this rule makes the buyer pay.</>
        : 'No solved run of the latest published version yet, so no costs are shown.'}</p>
      <ExportTable filename={filename}>
        <table>
          <thead><tr><th scope="col">Contract</th><th scope="col">From (seller)</th><th scope="col">To (buyer)</th>
            <th scope="col">Material</th><th scope="col">Weeks</th><th scope="col">State</th>
            {costRun && COSTS.map((k) => <th key={k} scope="col" className="num">{k.replace('_', ' ').toLowerCase()} (EUR)</th>)}
          </tr></thead>
          <tbody>{rows.map((c) => (
            <tr key={c.contract_id}>
              <td>{c.contract_id}</td>
              <td><Link to={`/graph${query({ q: c.seller })}`}>{c.seller_name}</Link> <span className="note">({c.seller})</span></td>
              <td><Link to={`/graph${query({ q: c.buyer })}`}>{c.buyer_name}</Link> <span className="note">({c.buyer})</span></td>
              <td>{c.material} {c.material_name}</td><td>{c.periods}</td><td>{c.active ? 'active' : 'inactive'}</td>
              {costRun && COSTS.map((k) => <td key={k} className="num">{c.costs[k] ? money(c.costs[k]) : '—'}</td>)}
            </tr>
          ))}</tbody>
        </table>
      </ExportTable>
    </>
  )
}

function Effects({ data }: { data: IncotermDetail }) {
  if (data.effects.length === 0) {
    return <p>No published version of {data.lineage_id} has changed {data.code} yet. Change it here, publish the
      draft, then solve the new version and its parent with the same policy on <Link to="/runs">Solve runs</Link>:
      the result shows up here.</p>
  }
  return (
    <>{data.effects.map((e) => (
      <section key={e.version} className="card">
        <h3>{e.version} (from {e.parent})</h3>
        <ul>{e.changes.map((c, i) => (
          <li key={i}>{c.change_type} {c.master_name} {c.business_key} {c.field_name}: {c.old_value ?? '—'} → {c.new_value ?? '—'}
            <span className="note"> ({c.change_reason})</span></li>
        ))}</ul>
        {e.comparison ? (
          <>
            <ExportTable filename={`${data.code}_${e.version}_effect`}>
              <table>
                <thead><tr><th scope="col">Under {e.comparison.policy}</th><th scope="col" className="num">{e.parent}</th>
                  <th scope="col" className="num">{e.version}</th><th scope="col" className="num">Change</th></tr></thead>
                <tbody>
                  <tr><th scope="row">Service</th><td className="num">{(e.comparison.service[0] * 100).toFixed(2)}%</td>
                    <td className="num">{(e.comparison.service[1] * 100).toFixed(2)}%</td>
                    <td className="num">{((e.comparison.service[1] - e.comparison.service[0]) * 100).toFixed(2)} pts</td></tr>
                  <tr><th scope="row">Total plan cost (EUR)</th><td className="num">{money(e.comparison.stage_2[0])}</td>
                    <td className="num">{money(e.comparison.stage_2[1])}</td>
                    <td className="num">{money(e.comparison.stage_2[1] - e.comparison.stage_2[0])}</td></tr>
                  {Object.entries(e.comparison.components).map(([k, [b, c]]) => (
                    <tr key={k}><th scope="row">{k.replace('_', ' ').toLowerCase()} (EUR)</th><td className="num">{money(b)}</td>
                      <td className="num">{money(c)}</td><td className="num">{money(c - b)}</td></tr>
                  ))}
                  <tr><th scope="row">Active contracts</th><td className="num">{e.comparison.active_contracts[0]}</td>
                    <td className="num">{e.comparison.active_contracts[1]}</td>
                    <td className="num">{e.comparison.active_contracts[1] - e.comparison.active_contracts[0]}</td></tr>
                </tbody>
              </table>
            </ExportTable>
            <p><Link to={`/compare${query({ base: e.comparison.base_run, compare: e.comparison.comparison_run })}`}>Full
              comparison</Link> · <Link to={`/decision${query({ run: e.comparison.comparison_run, baseline: e.comparison.base_run })}`}>Decision summary</Link></p>
          </>
        ) : <p className="note">Not solved yet: solve {e.version} and {e.parent} with the same policy to see the effect.</p>}
      </section>
    ))}</>
  )
}

function DraftChanges({ lineage, rows, onPublished }:
  { lineage: string; rows: IncotermDetail['draft_changes']; onPublished: (m: string) => void }) {
  const [purpose, setPurpose] = useState('')
  const [error, setError] = useState('')
  async function publish(e: FormEvent) {
    e.preventDefault()
    try {
      const r = await api.post<{ dataset_version_id: string }>(`/datasets/${enc(lineage)}/versions`, { purpose })
      onPublished(`Published ${r.dataset_version_id}. Solve it with a policy on Solve runs to see the effect.`)
    } catch (err) { setError((err as Error).message) }
  }
  return (
    <section className="card">
      <h2>Unpublished draft changes</h2>
      <p className="note">These are in the {lineage} draft, not yet in any published version, so no solve uses them yet.</p>
      <ul>{rows.map((c, i) => (
        <li key={i}>{c.change_type} {c.master_name} {c.business_key} {c.field_name}: {c.old_value ?? '—'} → {c.new_value ?? '—'}
          <span className="note"> ({c.change_reason})</span></li>
      ))}</ul>
      <form onSubmit={publish}>
        <label htmlFor="purpose">Publish the whole {lineage} draft: purpose</label>
        <input id="purpose" value={purpose} onChange={(e) => setPurpose(e.target.value)} required minLength={3} size={50} />{' '}
        <button type="submit">Publish</button>
        <p className="note">Needs the PUBLISHER role. Publishing validates the complete dataset and refuses it if anything is invalid.
          {' '}<Link to={`/datasets/${enc(lineage)}`}>See every change in the draft</Link>.</p>
        <ErrorBanner message={error} />
      </form>
    </section>
  )
}

function ReasonForm({ title, note, action, withDate, submit, onDone, onCancel }:
  { title: string; note: string; action: string; withDate?: boolean; submit: (reason: string, date: string) => Promise<unknown>;
    onDone: () => void; onCancel: () => void }) {
  const [reason, setReason] = useState('')
  const [date, setDate] = useState('')
  const [error, setError] = useState('')
  async function go(e: FormEvent) {
    e.preventDefault()
    try { await submit(reason, date); onDone() } catch (err) { setError((err as Error).message) }
  }
  return (
    <form onSubmit={go}>
      <fieldset>
        <legend>{title}</legend>
        <p className="note">{note}</p>
        {withDate && <><label htmlFor="end">Valid until (exclusive)</label>
          <input id="end" type="date" value={date} onChange={(e) => setDate(e.target.value)} required /></>}
        <label htmlFor="reason">Reason (required)</label>
        <input id="reason" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} size={60} />
        <p><button type="submit">{action}</button>{' '}<button type="button" className="secondary" onClick={onCancel}>Cancel</button></p>
        <ErrorBanner message={error} />
      </fieldset>
    </form>
  )
}

// =============================================================================
// Create and revise, with the impact preview
// =============================================================================
const BLANK: IncotermContent = {
  incoterm_code: '', description: '', buyer_pays_origin_transport: false, buyer_pays_main_carriage: true,
  buyer_pays_insurance: true, buyer_pays_import_duty: true, risk_transfer_stage: '', active_flag: true,
  legal_disclaimer: DISCLAIMER,
}

export function IncotermNew() {
  const { lineage } = useLineage()
  const navigate = useNavigate()
  const { data } = useApi<IncotermsResponse>(lineage ? `/datasets/${enc(lineage)}/incoterms` : null)
  if (!data) return <p className="loading">Loading…</p>
  return (
    <>
      <p><Link to={`/incoterms${query({ lineage })}`}>Incoterms</Link> › {lineage} › new</p>
      <h1>New Incoterm in the {lineage} draft</h1>
      <p>A new code is a modelling abstraction, not a legal term. It goes through the same effective dating,
        authority and reference checks as the supplied rules, and no contract uses it until one is moved onto it.</p>
      <Editor lineage={lineage} current={null} responsibilities={data.responsibilities}
              stages={[...new Set(data.incoterms.map((i) => i.content.risk_transfer_stage))]}
              onCancel={() => navigate(`/incoterms${query({ lineage })}`)}
              onSaved={(code) => navigate(`/incoterms/${enc(lineage)}/${enc(code)}`)} />
    </>
  )
}

function Editor({ lineage, current, responsibilities, stages = [], onSaved, onCancel }:
  { lineage: string; current: IncotermDetail['current']; responsibilities: Responsibility[]; stages?: string[];
    onSaved: (code: string) => void; onCancel: () => void }) {
  const { me } = useSession()
  const [form, setForm] = useState<IncotermContent>(current?.content ?? BLANK)
  const [reason, setReason] = useState('')
  const [from, setFrom] = useState('')
  const [impact, setImpact] = useState<IncotermImpact | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const code = form.incoterm_code.trim().toUpperCase()
  const set = <K extends keyof IncotermContent>(k: K, v: IncotermContent[K]) => setForm({ ...form, [k]: v })

  // Preview the impact whenever the form changes (after a short pause); nothing is saved
  useEffect(() => {
    if (!code) return
    let live = true
    const t = setTimeout(() => {
      api.post<IncotermImpact>(`/datasets/${enc(lineage)}/incoterms/${enc(code)}/impact`, { content: { ...form, incoterm_code: code } })
        .then((r) => { if (live) setImpact(r) })
        .catch((e) => { if (live) setImpact({ errors: [e.message], blocked: true } as IncotermImpact) })
    }, 400)
    return () => { live = false; clearTimeout(t) }
  }, [lineage, code, form])

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    const content = { ...form, incoterm_code: code }
    try {
      if (current) {
        await api.post(`/datasets/${enc(lineage)}/masters/incoterm_rules/records/${enc(code)}/versions`,
          { expected_version_id: current.record_version_id, content, reason, effective_from: from || null })
      } else {
        await api.post(`/datasets/${enc(lineage)}/masters/incoterm_rules/records`, { content, reason, effective_from: from || null })
      }
      onSaved(code)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save}>
      <fieldset>
        <legend>{current ? `Revise ${code}` : 'New Incoterm'}</legend>
        {me && !me.roles.includes(OWNER) && <p className="banner warn">Saving needs the {OWNER} role, which you don't have; the server will refuse it.</p>}
        <div className="grid">
          <div>
            <label htmlFor="code">Code</label>
            <input id="code" value={form.incoterm_code} onChange={(e) => set('incoterm_code', e.target.value)}
                   disabled={!!current} required pattern="[A-Za-z][A-Za-z0-9_\-]{1,15}" aria-describedby="code-note" />
            <p className="note" id="code-note">2-16 characters: a letter, then letters, digits, _ or -.</p>
          </div>
          <div>
            <label htmlFor="stage">Risk passes to the buyer at</label>
            <input id="stage" value={form.risk_transfer_stage} onChange={(e) => set('risk_transfer_stage', e.target.value)}
                   list="stages" required />
            <datalist id="stages">{stages.map((s) => <option key={s} value={s} />)}</datalist>
          </div>
        </div>
        <label htmlFor="desc">Description</label>
        <input id="desc" value={form.description} onChange={(e) => set('description', e.target.value)} required size={80} />
        <fieldset>
          <legend>The buyer pays</legend>
          {responsibilities.map((r) => (
            <label key={r.field} className="check">
              <input type="checkbox" checked={Boolean(form[r.field])}
                     onChange={(e) => set(r.field, e.target.checked as never)} /> {r.label}
              {r.note && <span className="note"> ({r.note})</span>}
            </label>
          ))}
        </fieldset>
        <label className="check">
          <input type="checkbox" checked={form.active_flag} onChange={(e) => set('active_flag', e.target.checked)} />
          {' '}Active: contracts may use it
        </label>
        <p className="note">Disclaimer (fixed): {DISCLAIMER}</p>
        <div className="grid">
          <div>
            <label htmlFor="from">Applies from (optional)</label>
            <input id="from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-describedby="from-note" />
            <p className="note" id="from-note">{current ? 'Empty: replaces the current version for its whole period. A date splits it: the old content stays valid before it.'
              : 'Empty: from the start of the planning horizon.'}</p>
          </div>
          <div>
            <label htmlFor="why">Reason (required)</label>
            <input id="why" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} size={50} />
          </div>
        </div>

        <ImpactPreview impact={code ? impact : null} />

        <p><button type="submit" disabled={busy || !!impact?.blocked}>{busy ? 'Saving…' : 'Save into the draft'}</button>{' '}
          <button type="button" className="secondary" onClick={onCancel}>Cancel</button></p>
        <ErrorBanner message={error} />
      </fieldset>
    </form>
  )
}

function ImpactPreview({ impact }: { impact: IncotermImpact | null }) {
  if (!impact) return null
  return (
    <section className="impact" aria-live="polite" aria-labelledby="impact-h">
      <h3 id="impact-h">Before you save: what this change affects</h3>
      {impact.errors.length > 0 && (
        <div className="banner error" role="alert"><strong>It would be refused:</strong>
          <ul>{impact.errors.map((e) => <li key={e}>{e}</li>)}</ul></div>
      )}
      {impact.fields?.length === 0 && impact.errors.length === 0 && <p className="note">No field differs from the current version yet.</p>}
      {impact.fields?.length > 0 && <p>Fields changed: {impact.fields.map((f) => `${f.field} (${String(f.old ?? '—')} → ${String(f.new)})`).join('; ')}.</p>}
      {impact.responsibility_moves?.length > 0 && (
        <table>
          <thead><tr><th scope="col">Cost responsibility</th><th scope="col">Now</th><th scope="col">After</th>
            <th scope="col" className="num">Cost on these contracts (EUR)</th><th scope="col">What happens</th></tr></thead>
          <tbody>{impact.responsibility_moves.map((m) => (
            <tr key={m.field}><th scope="row">{m.label}</th><td>{m.now}</td><td>{m.after}</td>
              <td className="num">{m.latest_run_eur === null ? '—' : <>{m.basis === 'estimate' && '≈ '}{money(m.latest_run_eur)}
                <span className="note"> ({m.basis})</span></>}</td>
              <td className="note">{m.effect}</td></tr>
          ))}</tbody>
        </table>
      )}
      {impact.responsibility_moves?.some((m) => m.basis) && impact.cost_run &&
        <p className="note">Priced on the shipments of {impact.cost_run}. “Actual” is what that run charged; “estimate” is what the
          buyer would pay on the same shipments, worked out the way the model charges it (the run holds nothing for a leg the
          seller paid).</p>}
      {impact.contracts && (impact.contracts.length > 0
        ? <p>{impact.contracts.length} active contract{impact.contracts.length !== 1 && 's'} use this rule:{' '}
            {impact.contracts.map((c) => `${c.contract_id} (${c.seller_name} → ${c.buyer_name}, ${c.material})`).join('; ')}.</p>
        : <p className="note">No active contract uses this rule, so no plan changes until a contract is moved onto it.</p>)}
    </section>
  )
}
