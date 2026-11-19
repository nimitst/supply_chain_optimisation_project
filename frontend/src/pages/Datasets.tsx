import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { api, query } from '../api'
import { ErrorBanner, ExportTable } from '../components'
import { human, when } from '../format'
import { useApi } from '../hooks'
import { useSession } from '../session'
import type {
  Cell, DatasetDetail, DraftChange, FieldSpec, LineageSummary, MasterRecords, RecordDetail,
} from '../types'

// Dataset screens (CAP-F-001..F-004, F-027, F-030, D-003..D-012), moved from the server pages.
// A dataset (lineage) starts as an imported package. Every edit adds a record version to the
// lineage's draft; publishing validates all 25 masters together and freezes an immutable,
// hashed version that solves are pinned to. Authority, schema, reference and "someone changed
// it first" checks are the server's: the screens only show its answer.

const enc = encodeURIComponent
const date = (iso: string | null | undefined) => (iso ? when(iso).slice(0, 10) : '')
const EDITORS = ['DATA_EDITOR', 'COMMERCIAL_DATA_OWNER']

// A value with its plain name first and the ID beside it (lead review: names, not IDs)
function Named({ value, names }: { value: Cell | undefined; names?: Record<string, string> }) {
  if (value === null || value === undefined || value === '') return <>—</>
  if (typeof value === 'boolean') return <>{value ? 'yes' : 'no'}</>
  const name = names?.[String(value)]
  return name ? <>{name} <span className="note">({String(value)})</span></> : <>{String(value)}</>
}

function Crumbs({ lineage, master, last }: { lineage?: string; master?: string; last?: string }) {
  return (
    <p><Link to="/datasets">Datasets</Link>
      {lineage && <> › {master || last ? <Link to={`/datasets/${enc(lineage)}`}>{lineage}</Link> : lineage}</>}
      {master && <> › {last ? <Link to={`/datasets/${enc(lineage!)}/${enc(master)}`}>{human(master)}</Link> : human(master)}</>}
      {last && <> › {last}</>}
    </p>
  )
}

// =============================================================================
// All datasets
// =============================================================================
export function DatasetList() {
  const { data, error } = useApi<LineageSummary[]>('/datasets')
  const [starting, setStarting] = useState(false)
  return (
    <>
      <h1>Datasets</h1>
      <p>Each dataset starts as an imported package of 25 tables. Changes are saved as new record versions in the
        dataset's <strong>draft</strong>; nothing is overwritten. <strong>Publishing</strong> checks all 25 tables
        together and freezes a numbered version (for example BASE@v2). A solve always uses a published version,
        never the draft.</p>
      <ErrorBanner message={error} />
      {data && (
        <ExportTable filename="datasets">
          <table>
            <thead><tr><th scope="col">Dataset</th><th scope="col">Imported from</th><th scope="col">Imported</th>
              <th scope="col" className="num">Current records</th><th scope="col" className="num">Record versions</th>
              <th scope="col">Latest published</th><th scope="col">Last change</th></tr></thead>
            <tbody>{data.map((l) => (
              <tr key={l.lineage_id}>
                <th scope="row"><Link to={`/datasets/${enc(l.lineage_id)}`}>{l.lineage_id}</Link></th>
                <td>{l.package ?? '—'}{l.sha && <><br /><span className="note">checksum {l.sha.slice(0, 12)}… checked on import</span></>}</td>
                <td>{date(l.loaded) || '—'}</td>
                <td className="num">{l.current}</td><td className="num">{l.versions}</td>
                <td>{l.latest ?? 'not published yet'}{l.published > 0 && <span className="note"> ({l.published} version{l.published !== 1 && 's'})</span>}</td>
                <td>{date(l.last_change)}</td>
              </tr>
            ))}</tbody>
          </table>
        </ExportTable>
      )}
      {!data && !error && <p className="loading">Loading datasets…</p>}
      {data && (starting ? <NewDataset onCancel={() => setStarting(false)} />
        : <p><button type="button" onClick={() => setStarting(true)}>Start a new dataset</button></p>)}
    </>
  )
}

// A new, independent dataset from a supplied package (CAP-F-030): its own draft, versions and
// runs, sharing nothing with the dataset it was copied from
function NewDataset({ onCancel }: { onCancel: () => void }) {
  const { me } = useSession()
  const navigate = useNavigate()
  const { data: packages } = useApi<{ package_id: string; sha: string; loaded: string }[]>('/packages')
  const [name, setName] = useState('')
  const [pkg, setPkg] = useState('BASE')
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function go(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    const lineage = name.trim().toUpperCase()
    try {
      await api.post('/datasets', { lineage_id: lineage, package_id: pkg, reason })
      navigate(`/datasets/${enc(lineage)}`)
    } catch (err) { setError((err as Error).message) } finally { setBusy(false) }
  }
  return (
    <form onSubmit={go}>
      <fieldset>
        <legend>Start a new dataset</legend>
        <p className="note">Copies every record of a supplied package into a new dataset with its own draft and versions.
          Changes to it never touch the original, and results of the original stay current.</p>
        {me && !me.roles.includes('IMPORTER') &&
          <p className="banner warn">This needs the IMPORTER role, which you don't have; the server will refuse it.</p>}
        <div className="grid">
          <div>
            <label htmlFor="ds-name">Name</label>
            <input id="ds-name" value={name} onChange={(e) => setName(e.target.value)} required
                   pattern="[A-Za-z][A-Za-z0-9\-]{1,29}" aria-describedby="ds-name-note" />
            <p className="note" id="ds-name-note">2–30 characters: letters, digits and dashes, e.g. SUPPLIER-EXIT.</p>
          </div>
          <div>
            <label htmlFor="ds-pkg">Start from package</label>
            <select id="ds-pkg" value={pkg} onChange={(e) => setPkg(e.target.value)}>
              {(packages ?? [{ package_id: 'BASE' }]).map((p) => <option key={p.package_id}>{p.package_id}</option>)}
            </select>
          </div>
        </div>
        <label htmlFor="ds-why">Reason (required): what this data reality is for</label>
        <input id="ds-why" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} size={60} />
        <p><button type="submit" disabled={busy}>{busy ? 'Copying 25 tables…' : 'Start dataset'}</button>{' '}
          <button type="button" className="secondary" onClick={onCancel}>Cancel</button></p>
        <ErrorBanner message={error} />
      </fieldset>
    </form>
  )
}

// =============================================================================
// One dataset: its draft, publishing, versions and tables
// =============================================================================
export function DatasetPage() {
  const { lineage = '' } = useParams()
  const { data, error, reload } = useApi<DatasetDetail>(`/datasets/${enc(lineage)}`)
  const [done, setDone] = useState('')
  if (!data) return error ? <><Crumbs lineage={lineage} /><ErrorBanner message={error} /></> : <p className="loading">Loading {lineage}…</p>
  const finished = (m: string) => { setDone(m); reload() }
  const { draft } = data

  return (
    <>
      <Crumbs lineage={lineage} />
      <h1>{lineage}</h1>
      <div aria-live="polite">{done && <p className="banner ok">{done}</p>}</div>

      <h2>Draft: changes not published yet</h2>
      <p className="note">Compared with {draft.parent ?? 'nothing (not published yet)'}. Solves can't use these until the
        draft is published.</p>
      {draft.changes.length > 0
        ? <Changes lineage={lineage} rows={draft.changes} names={draft.names ?? {}} />
        : <p>No unpublished changes.</p>}
      {draft.changes.length > 0 || data.versions.length === 0
        ? <Publish lineage={lineage} changes={draft.changes.length} onDone={finished} />
        : <p className="note">Nothing to publish. To change data, open a table below, find the record and choose
          <strong> Change</strong>, or <strong>Add a record</strong>; changes collect here until you publish them.</p>}

      <h2>Published versions</h2>
      <Versions lineage={lineage} data={data} onDone={finished} />

      <h2>Tables</h2>
      <p className="note">The 25 tables of the dataset. Open one to find, change, add or retire records.</p>
      <ExportTable filename={`${lineage}_tables`}>
        <table>
          <thead><tr><th scope="col">Table</th><th scope="col" className="num">Current records</th></tr></thead>
          <tbody>{data.masters.map((m) => (
            <tr key={m.name}>
              <th scope="row"><Link to={`/datasets/${enc(lineage)}/${enc(m.name)}`}>{human(m.name)}</Link></th>
              <td className="num">{m.current_records}</td>
            </tr>
          ))}</tbody>
        </table>
      </ExportTable>
    </>
  )
}

function Changes({ lineage, rows, names }: { lineage: string; rows: DraftChange[]; names: Record<string, string> }) {
  return (
    <ExportTable filename={`${lineage}_draft_changes`}>
      <table>
        <thead><tr><th scope="col">Change</th><th scope="col">Table</th><th scope="col">Record</th><th scope="col">Field</th>
          <th scope="col">Was</th><th scope="col">Now</th><th scope="col">Weeks affected</th><th scope="col">Reason</th></tr></thead>
        <tbody>{rows.map((c, i) => (
          <tr key={i}>
            <td><span className="tag neutral">{c.change_type}</span></td>
            <td>{human(c.master_name)}</td>
            <td><Link to={`/datasets/${enc(lineage)}/${enc(c.master_name)}/record${query({ key: c.business_key })}`}>
              {c.record_name || c.business_key}</Link>
              {c.record_name && c.record_name !== c.business_key && <><br /><span className="note">{c.business_key}</span></>}</td>
            <td>{c.field_name ? human(c.field_name) : '—'}</td>
            <td><Named value={c.old_value} names={names} /></td>
            <td><Named value={c.new_value} names={names} /></td>
            <td>{c.affected_periods || '—'}</td>
            <td>{c.change_reason}</td>
          </tr>
        ))}</tbody>
      </table>
    </ExportTable>
  )
}

function Publish({ lineage, changes, onDone }: { lineage: string; changes: number; onDone: (m: string) => void }) {
  const { me } = useSession()
  const [purpose, setPurpose] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function go(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const r = await api.post<{ dataset_version_id: string }>(`/datasets/${enc(lineage)}/versions`, { purpose })
      setPurpose('')
      onDone(`Published ${r.dataset_version_id}. Solve it on Solve runs, then compare it with the version before.`)
    } catch (err) { setError((err as Error).message) } finally { setBusy(false) }
  }
  return (
    <form onSubmit={go}>
      <fieldset>
        <legend>Publish the draft as a new version</legend>
        {me && !me.roles.includes('PUBLISHER') &&
          <p className="banner warn">Publishing needs the PUBLISHER role, which you don't have; the server will refuse it.</p>}
        {changes === 0 && <p className="note">There are no changes, so a new version would be identical to the latest.</p>}
        <label htmlFor="purpose">Purpose (required): what this version is for</label>
        <input id="purpose" value={purpose} onChange={(e) => setPurpose(e.target.value)} required minLength={3} size={60} />
        <p className="note">All 25 tables are checked together. If anything fails, nothing is published and the reason is shown.</p>
        <button type="submit" disabled={busy}>{busy ? 'Checking and publishing…' : 'Publish'}</button>
        <ErrorBanner message={error} />
      </fieldset>
    </form>
  )
}

function Versions({ lineage, data, onDone }: { lineage: string; data: DatasetDetail; onDone: (m: string) => void }) {
  const [withdrawing, setWithdrawing] = useState('')
  if (data.versions.length === 0) return <p>Not published yet.</p>
  return (
    <>
      <ExportTable filename={`${lineage}_versions`}>
        <table>
          <thead><tr><th scope="col">Version</th><th scope="col">Published</th><th scope="col">By</th><th scope="col">Purpose</th>
            <th scope="col">Fingerprint</th><th scope="col" className="num">Record versions</th><th scope="col">State</th>
            <th scope="col">Use it</th></tr></thead>
          <tbody>{data.versions.map((v) => (
            <tr key={v.dataset_version_id}>
              <th scope="row">{v.dataset_version_id}
                {v.parent_dataset_version_id && <><br /><span className="note">changed from {v.parent_dataset_version_id}</span></>}</th>
              <td>{when(v.published_at)}</td><td>{v.published_by}</td><td>{v.purpose}</td>
              <td><code>{v.dataset_content_hash.slice(0, 12)}…</code>
                {v.source_package_unchanged && <><br /><span className="note">same as the imported package</span></>}</td>
              <td className="num">{v.resolved_record_version_count}</td>
              <td>{v.withdrawn_at
                ? <><span className="tag warn">WITHDRAWN</span> <span className="note">{v.withdrawal_reason}</span></>
                : <span className="tag good">AVAILABLE</span>}</td>
              <td>{!v.withdrawn_at && <>
                <Link to={`/runs${query({ dataset: v.dataset_version_id })}`}>Solve</Link>
                {' · '}<button type="button" className="secondary small" onClick={() => setWithdrawing(v.dataset_version_id)}>Withdraw</button>
              </>}</td>
            </tr>
          ))}</tbody>
        </table>
      </ExportTable>
      {withdrawing && (
        <ReasonForm title={`Withdraw ${withdrawing}`} action="Withdraw"
                    note="No new solve can use a withdrawn version, and results that used it show as STALE. Its records and history are kept. Needs the PUBLISHER role."
                    submit={(reason) => api.post(`/dataset-versions/${enc(withdrawing)}/withdraw`, { reason })}
                    onCancel={() => setWithdrawing('')}
                    onDone={() => { const v = withdrawing; setWithdrawing(''); onDone(`Withdrew ${v}. Runs that used it now show as STALE.`) }} />
      )}
    </>
  )
}

// =============================================================================
// One table
// =============================================================================
export function MasterPage() {
  const { lineage = '', master = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  const [text, setText] = useState(q)
  const { data, error } = useApi<MasterRecords>(`/datasets/${enc(lineage)}/masters/${enc(master)}${query({ q, limit: '500' })}`)
  const columns = data ? data.columns.filter((c) => !data.key.includes(c)).slice(0, 6) : []

  return (
    <>
      <Crumbs lineage={lineage} master={master} />
      <h1>{human(master)} <span className="note">in {lineage}</span></h1>
      <div className="graph-controls">
        <form role="search" onSubmit={(e) => { e.preventDefault(); setParams(query({ q: text })) }}>
          <label htmlFor="q">Find by name or ID</label>
          <input id="q" value={text} onChange={(e) => setText(e.target.value)} />{' '}
          <button type="submit">Search</button>
        </form>
        <div className="actions">
          <Link className="button" to={`/datasets/${enc(lineage)}/${enc(master)}/new`}>Add a record</Link>
        </div>
      </div>
      <ErrorBanner message={error} />
      {data && (
        <>
          <p className="note">{data.total} current record{data.total !== 1 && 's'}{q && ` matching “${q}”`}
            {data.total > data.records.length && `, showing the first ${data.records.length}`}. Current means valid at the
            start of the plan in the draft, so unpublished changes are included. Open a record for every field and its history.</p>
          <ExportTable filename={`${lineage}_${master}`}>
            <table>
              <thead><tr><th scope="col">Record</th>{columns.map((c) => <th key={c} scope="col">{human(c)}</th>)}
                <th scope="col">Valid</th></tr></thead>
              <tbody>{data.records.map((r) => (
                <tr key={r.record_version_id}>
                  <th scope="row"><Link to={`/datasets/${enc(lineage)}/${enc(master)}/record${query({ key: r.business_key })}`}>
                    {r.name || r.business_key}</Link>
                    {r.name && r.name !== r.business_key && <><br /><span className="note">{r.business_key}</span></>}</th>
                  {columns.map((c) => <td key={c}><Named value={r.content[c]} names={data.names} /></td>)}
                  <td>{date(r.effective.lower)} → {date(r.effective.upper) || 'open'}</td>
                </tr>
              ))}</tbody>
            </table>
          </ExportTable>
        </>
      )}
      {!data && !error && <p className="loading">Loading…</p>}
    </>
  )
}

// =============================================================================
// One record: every field, change, end-date, retire, history
// =============================================================================
export function RecordPage() {
  const { lineage = '', master = '' } = useParams()
  const [params] = useSearchParams()
  const key = params.get('key') ?? ''
  const navigate = useNavigate()
  const base = `/datasets/${enc(lineage)}/masters/${enc(master)}/records/${enc(key)}`
  const { data, error, reload } = useApi<RecordDetail>(base)
  const [mode, setMode] = useState<'' | 'edit' | 'end' | 'retire'>('')
  const [done, setDone] = useState('')

  if (!data) return error ? <><Crumbs lineage={lineage} master={master} last={key} /><ErrorBanner message={error} /></>
    : <p className="loading">Loading {key}…</p>
  const cur = data.current
  const finished = (m: string) => { setMode(''); setDone(m); reload() }
  const content = cur?.content ?? data.history[data.history.length - 1]?.content ?? {}

  return (
    <>
      <Crumbs lineage={lineage} master={master} last={data.name || key} />
      <h1>{data.name || key}</h1>
      <p className="note">{human(master)} · {key} · in the {lineage} draft</p>
      <div aria-live="polite">{done && <p className="banner ok">{done}</p>}</div>
      {!cur && <p className="banner warn">This record isn't valid at the start of the plan (retired, ended or not yet
        started). Its history is below.</p>}

      <table><tbody>{data.fields.map((f) => (
        <tr key={f.name}><th scope="row">{human(f.name)}{f.key && <span className="note"> (part of the ID)</span>}</th>
          <td><Named value={content[f.name]} names={data.names} /></td></tr>
      ))}
        {cur && <tr><th scope="row">Valid</th><td>from {date(cur.effective.lower)}
          {cur.effective.upper ? ` to ${date(cur.effective.upper)} (exclusive)` : ', open-ended'}</td></tr>}
      </tbody></table>

      {cur && (
        <p className="actions-row">
          <button type="button" onClick={() => setMode('edit')}>Change</button>{' '}
          <button type="button" className="secondary" onClick={() => setMode('end')}>End-date</button>{' '}
          <button type="button" className="secondary" onClick={() => setMode('retire')}>Retire</button>{' '}
          <Link className="button secondary" to={`/datasets/${enc(lineage)}/${enc(master)}/new${query({ from: key })}`}>Copy as a new record</Link>
        </p>
      )}
      {mode === 'edit' && cur && (
        <RecordEditor fields={data.fields} initial={cur.content} names={data.names} isNew={false}
                      onCancel={() => setMode('')}
                      submit={(content, reason, from) => api.post(`${base}/versions`,
                        { expected_version_id: cur.record_version_id, content, reason, effective_from: from || null })}
                      onDone={() => finished(`Saved a new version into the ${lineage} draft. Publish the draft to use it in a solve.`)} />
      )}
      {mode === 'end' && cur && (
        <ReasonForm title="End-date this record" action="End-date" withDate
                    note="It stops being valid on this date (exclusive); earlier weeks keep it. Use this for something that closes or expires mid-plan."
                    submit={(reason, d) => api.post(`${base}/end-date`, { expected_version_id: cur.record_version_id, effective_to: d, reason })}
                    onCancel={() => setMode('')} onDone={() => finished(`End-dated in the ${lineage} draft.`)} />
      )}
      {mode === 'retire' && cur && (
        <ReasonForm title="Retire this record" action="Retire"
                    note="It leaves the dataset when the draft is published; its history is kept. Refused while other records still refer to it."
                    submit={(reason) => api.post(`${base}/retire`, { expected_version_id: cur.record_version_id, reason })}
                    onCancel={() => setMode('')}
                    onDone={() => navigate(`/datasets/${enc(lineage)}/${enc(master)}`)} />
      )}

      <h2>History</h2>
      <p className="note">Every version ever recorded. A change adds a version and closes the one it replaces; nothing is deleted.</p>
      <ExportTable filename={`${lineage}_${master}_${key}_history`}>
        <table>
          <thead><tr><th scope="col">Recorded</th><th scope="col">Valid</th><th scope="col">State</th><th scope="col">By</th>
            <th scope="col">Reason</th><th scope="col">What changed</th></tr></thead>
          <tbody>{[...data.history].reverse().map((h, i, all) => {
            const before = all[i + 1]?.content
            const diff = before ? Object.keys(h.content).filter((k) => String(h.content[k]) !== String(before[k])) : []
            return (
              <tr key={h.record_version_id}>
                <td>{when(h.recorded_at)}</td>
                <td>{date(h.effective.lower)} → {date(h.effective.upper) || 'open'}</td>
                <td>{h.superseded_at ? <span className="tag neutral">REPLACED</span>
                  : !h.active_flag ? <span className="tag warn">RETIRED</span> : <span className="tag good">CURRENT</span>}</td>
                <td>{h.actor_id}</td><td>{h.change_reason}</td>
                <td className="note">{!before ? 'first version'
                  : diff.length === 0 ? 'same content (validity or state changed)'
                  : diff.map((k) => `${human(k)}: ${String(before[k] ?? '—')} → ${String(h.content[k] ?? '—')}`).join('; ')}</td>
              </tr>
            )
          })}</tbody>
        </table>
      </ExportTable>
    </>
  )
}

export function RecordNew() {
  const { lineage = '', master = '' } = useParams()
  const navigate = useNavigate()
  // The form starts as a copy: of the record given by ?from=, else of the table's first record
  const [params] = useSearchParams()
  const from = params.get('from') ?? ''
  const { data: list, error } = useApi<MasterRecords>(from ? null : `/datasets/${enc(lineage)}/masters/${enc(master)}?limit=1`)
  const source = from || list?.records[0]?.business_key
  const { data: rec } = useApi<RecordDetail>(source
    ? `/datasets/${enc(lineage)}/masters/${enc(master)}/records/${enc(source)}` : null)

  if (error) return <ErrorBanner message={error} />
  if (!rec) return <p className="loading">Loading…</p>
  return (
    <>
      <Crumbs lineage={lineage} master={master} last="new record" />
      <h1>Add a record to {human(master)}</h1>
      <p>The form starts as a copy of <strong>{rec.name || source}</strong>: change the ID fields and
        whatever differs. It goes into the {lineage} draft with the same checks as any change: the IDs it refers to
        must exist, and you need the right role.</p>
      <RecordEditor fields={rec.fields} initial={rec.current?.content ?? {}} names={rec.names} isNew
                    onCancel={() => navigate(`/datasets/${enc(lineage)}/${enc(master)}`)}
                    submit={(content, reason, from) => api.post(`/datasets/${enc(lineage)}/masters/${enc(master)}/records`,
                      { content, reason, effective_from: from || null })}
                    onDone={(content) => navigate(`/datasets/${enc(lineage)}/${enc(master)}/record${query({
                      key: rec.fields.filter((f) => f.key).map((f) => String(content[f.name])).join('|') })}`)} />
    </>
  )
}

const types = (f: FieldSpec) => (Array.isArray(f.type) ? f.type : [f.type])

function RecordEditor({ fields, initial, names, isNew, submit, onDone, onCancel }:
  { fields: FieldSpec[]; initial: Record<string, Cell>; names: Record<string, string>; isNew: boolean;
    submit: (content: Record<string, string>, reason: string, from: string) => Promise<unknown>;
    onDone: (content: Record<string, string>) => void; onCancel: () => void }) {
  const { me } = useSession()
  const [form, setForm] = useState<Record<string, string>>(
    Object.fromEntries(fields.map((f) => [f.name, initial[f.name] === null || initial[f.name] === undefined ? '' : String(initial[f.name])])))
  const [reason, setReason] = useState('')
  const [from, setFrom] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const changed = fields.filter((f) => form[f.name] !== (initial[f.name] === null || initial[f.name] === undefined ? '' : String(initial[f.name])))

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try { await submit(form, reason, from); onDone(form) } catch (err) { setError((err as Error).message) } finally { setBusy(false) }
  }

  return (
    <form onSubmit={save}>
      <fieldset>
        <legend>{isNew ? 'New record' : 'Change this record'}</legend>
        {me && !EDITORS.some((r) => me.roles.includes(r)) &&
          <p className="banner warn">Saving needs DATA_EDITOR (or COMMERCIAL_DATA_OWNER for contracts, Incoterms, prices, duty
            and exchange rates), which you don't have; the server will refuse it.</p>}
        <div className="grid">{fields.map((f) => {
          const id = `f_${f.name}`
          const t = types(f)
          const locked = f.key && !isNew
          return (
            <div key={f.name}>
              <label htmlFor={id}>{human(f.name)}{f.key && ' (part of the ID)'}{t.includes('null') && ' (optional)'}</label>
              {t.includes('boolean') ? (
                <select id={id} value={form[f.name]} onChange={(e) => setForm({ ...form, [f.name]: e.target.value })}>
                  <option value="true">yes</option><option value="false">no</option>
                </select>
              ) : f.enum ? (
                <select id={id} value={form[f.name]} onChange={(e) => setForm({ ...form, [f.name]: e.target.value })}>
                  {t.includes('null') && <option value="">—</option>}
                  {f.enum.filter((o) => o !== null).map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              ) : (
                <input id={id} value={form[f.name]} readOnly={locked}
                       inputMode={t.includes('number') || t.includes('integer') ? 'decimal' : undefined}
                       onChange={(e) => setForm({ ...form, [f.name]: e.target.value })} />
              )}
              {names[form[f.name]] && <p className="note">{names[form[f.name]]}</p>}
            </div>
          )
        })}</div>
        <div className="grid">
          <div>
            <label htmlFor="from">Applies from (optional)</label>
            <input id="from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-describedby="from-note" />
            <p className="note" id="from-note">{isNew ? 'Empty: from the start of the plan.'
              : 'Empty: replaces the current version for its whole period. A date splits it: the old values stay valid before that date.'}</p>
          </div>
          <div>
            <label htmlFor="why">Reason (required)</label>
            <input id="why" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} size={50} />
          </div>
        </div>
        {!isNew && <p className="note">{changed.length === 0 ? 'Nothing changed yet.'
          : `Changing: ${changed.map((f) => `${human(f.name)} (${String(initial[f.name] ?? '—')} → ${form[f.name] || '—'})`).join('; ')}.`}</p>}
        <p className="note">The server checks types, references to other records, Incoterm rules and your role, and refuses
          the change if someone saved a newer version of this record meanwhile.</p>
        <p><button type="submit" disabled={busy || (!isNew && changed.length === 0)}>{busy ? 'Saving…' : 'Save into the draft'}</button>{' '}
          <button type="button" className="secondary" onClick={onCancel}>Cancel</button></p>
        <ErrorBanner message={error} />
      </fieldset>
    </form>
  )
}

export function ReasonForm({ title, note, action, withDate, submit, onDone, onCancel }:
  { title: string; note: string; action: string; withDate?: boolean; submit: (reason: string, date: string) => Promise<unknown>;
    onDone: () => void; onCancel: () => void }) {
  const [reason, setReason] = useState('')
  const [d, setD] = useState('')
  const [error, setError] = useState('')
  async function go(e: FormEvent) {
    e.preventDefault()
    try { await submit(reason, d); onDone() } catch (err) { setError((err as Error).message) }
  }
  return (
    <form onSubmit={go}>
      <fieldset>
        <legend>{title}</legend>
        <p className="note">{note}</p>
        {withDate && <><label htmlFor="until">Valid until (exclusive)</label>
          <input id="until" type="date" value={d} onChange={(e) => setD(e.target.value)} required /></>}
        <label htmlFor="reason">Reason (required)</label>
        <input id="reason" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} size={60} />
        <p><button type="submit">{action}</button>{' '}<button type="button" className="secondary" onClick={onCancel}>Cancel</button></p>
        <ErrorBanner message={error} />
      </fieldset>
    </form>
  )
}
