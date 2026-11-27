// Plain words for solver and system terms, the same on every screen (lead review: names and
// plain terms, not IDs or jargon). Each helper keeps the exact technical term available for a
// tooltip, so the wording is simpler but never less exact: a stale, failed or unproven run is
// never described as current or best.

type RunLike = {
  run_id: string
  dataset_version_id: string
  policy_configuration_id: string
  requested_at?: string | null
  finished_at?: string | null
  state?: string
  label: string
  solver_status?: string | null
  stage_1_status?: string | null
  validation_pass?: boolean | null
  progress?: string | null
  message?: string | null
}

const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

// "6 Nov 12:09" from an ISO time (local time of the server's answer, as the other screens show)
export function shortTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const [d, t] = iso.slice(0, 16).split('T')
  const [, m, day] = d.split('-')
  return `${Number(day)} ${months[Number(m) - 1]} ${t ?? ''}`.trim()
}

// A run named by what it solved: "BASE@v1 with DEFAULT@v1, 6 Nov 12:09"
export function runName(r: RunLike): string {
  return `${r.dataset_version_id} with ${r.policy_configuration_id}, ${shortTime(r.finished_at ?? r.requested_at)}`
}

export type Status = { text: string; kind: 'good' | 'warn' | 'bad' | 'neutral'; explain: string }

// The run's state in words. `label` is the server's exact label (capstone/jobs/runs.py label()).
export function runStatus(label: string): Status {
  const tags = label.split(' / ')
  switch (tags[0]) {
    case 'QUEUED': return { text: 'Waiting to start', kind: 'neutral', explain: 'Queued: the worker will pick it up next.' }
    case 'RUNNING': return { text: 'Solving…', kind: 'neutral', explain: 'Running: the worker is solving it now.' }
    case 'CANCELLED': return { text: 'Cancelled', kind: 'neutral', explain: 'Cancelled before it finished; no plan.' }
    case 'FAILED': return { text: 'Failed: no valid plan', kind: 'bad', explain: 'Failed: an error, or the plan did not pass independent validation. Never use it as a plan.' }
    case 'INFEASIBLE': return { text: 'No plan possible', kind: 'bad', explain: 'Infeasible: no plan can meet the hard rules (for example safety stock) with this data and policy.' }
    case 'INTERRUPTED': return { text: 'Stopped unexpectedly', kind: 'bad', explain: 'Interrupted: the worker stopped reporting progress. Solve again.' }
  }
  if (tags.includes('EVIDENCE MISSING')) return { text: 'Evidence files missing', kind: 'bad',
    explain: `${label}. EVIDENCE MISSING: the run's plan and check files are no longer on disk, so its numbers can't be checked, traced or compared. Solve again before using it.` }
  const stale = tags[0].startsWith('STALE')
  const unproven = tags.includes('SHORTAGE NOT PROVEN MINIMAL')
  const notBest = tags.includes('TIME-LIMITED') || tags.includes('HEURISTIC')
  const text = [stale ? 'Out of date' : 'Up to date',
    unproven ? 'unmet demand not proven lowest' : notBest ? 'service proven best · cost not proven lowest' : 'proven best plan'].join(' · ')
  const explain = [
    stale ? 'STALE: its dataset or policy has been withdrawn or replaced by a newer version; solve again before acting on it.'
      : 'CURRENT: it used the latest available dataset and policy versions.',
    unproven && 'SHORTAGE NOT PROVEN MINIMAL: step 1 (Protect service) stopped at its time limit, so less unmet demand might be possible.',
    tags.includes('TIME-LIMITED') && 'TIME-LIMITED: a later step (cost or tie-break) stopped at its time limit with a valid plan, so the cost is not proven lowest. Service is still proven best unless the tag says otherwise.',
    tags.includes('HEURISTIC') && 'HEURISTIC: insurance, duty and markup are priced at estimated unit values, so even a finished cost step proves the lowest cost only for those estimates.',
  ].filter(Boolean).join(' ')
  return { text, kind: stale || unproven ? 'warn' : 'good', explain: `${label}. ${explain}` }
}

const SOLVER: Record<string, string> = {
  optimal: 'proven best for its step',
  feasible_time_limited: 'stopped at its time limit with a valid plan',
  infeasible: 'no plan meets the hard rules',
  solver_failed: 'the solver found no plan',
  skipped_kept_stage_2: 'kept the cost step’s plan',
}
export const solverWords = (s: string | null | undefined) => (s ? SOLVER[s] ?? s.replace(/_/g, ' ') : '—')

// One sentence on how the run ended, or what it is doing now
export function outcome(r: RunLike): string {
  if (r.state === 'RUNNING') return r.progress ? `Working: ${r.progress.split('\n')[0]}` : 'Working…'
  if (r.state === 'QUEUED') return 'Waiting for the worker.'
  if (r.state === 'SUCCEEDED') {
    const checked = r.validation_pass ? 'Plan checked independently and valid.' : 'Plan did NOT pass independent validation.'
    const solver = r.solver_status === 'optimal' ? ' Proven best.' : ' Solver stopped at its time limit, so it isn’t proven best.'
    return checked + solver
  }
  return (r.message ?? '').split('\n')[0]
}

// The solve method in words, from the run's method record
export function methodWords(m: Record<string, string | number>): string {
  const parts = [`${m.solver ?? 'solver'}`]
  if (m.time_limit_seconds) parts.push(`up to ${m.time_limit_seconds} s for steps 2 and 3 (cost and tie-break)`)
  if (m.stage1_time_limit_seconds) parts.push(`${m.stage1_time_limit_seconds} s for step 1 (Protect service)`)
  if (m.iterations) parts.push(`${m.iterations} value-estimate pass${Number(m.iterations) === 1 ? '' : 'es'}`)
  if (m.mip_gap !== undefined) parts.push(`stops within ${(Number(m.mip_gap) * 100).toFixed(2)}% of the best possible`)
  return parts.join(', ')
}

const ROLES: Record<string, string> = {
  ADMIN: 'manage accounts', IMPORTER: 'import data', DATA_EDITOR: 'edit data',
  COMMERCIAL_DATA_OWNER: 'edit contracts and prices', PUBLISHER: 'publish datasets', POLICY_OWNER: 'create policies',
  EXCEPTION_APPROVER: 'approve exceptions', PLANNER: 'run solves',
}
export const roleWords = (roles: string[]) => roles.map((r) => ROLES[r] ?? r.toLowerCase().replace(/_/g, ' '))
