// One honest word for a run's state (CAP-F-025), coloured the same way as the server pages
// (capstone/app/templates/_run_tag.html): a stale or failed result never looks current.
export function RunTag({ label }: { label: string }) {
  const kind = label.startsWith('CURRENT') && !label.includes('NOT PROVEN') ? 'good'
    : ['FAILED', 'INFEASIBLE', 'INTERRUPTED'].includes(label) ? 'bad'
    : label.startsWith('STALE') || label.includes('NOT PROVEN') ? 'warn' : 'neutral'
  return <span className={`tag ${kind}`}>{label}</span>
}

export function ErrorBanner({ message }: { message: string }) {
  return <div aria-live="polite">{message && <p className="banner error" role="alert">{message}</p>}</div>
}
