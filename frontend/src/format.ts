// How numbers and times are shown, matching the server pages' filters (capstone/app/main.py).

// The validator's quantity tolerance (validate_run.TOL["quantity"][0]). A weighted shortage
// within it is solver round-off (e.g. 2e-13), shown as 0, so "zero shortage" means the same
// here as in validation. capstone/tests/test_api.py checks the two stay equal.
export const QUANTITY_TOL = 1e-5

const n2 = new Intl.NumberFormat('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const n1 = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 1 })

export function shortage(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—'
  if (Math.abs(v) <= QUANTITY_TOL) return '0'
  return Math.abs(v) >= 1 ? n2.format(v) : v.toPrecision(3)
}

export function money(v: number | null | undefined): string {
  return v === null || v === undefined ? '—' : n2.format(v)
}

export function when(iso: string | null | undefined): string {
  return iso ? iso.slice(0, 19).replace('T', ' ') : ''
}

// A metric value in its unit, as the comparison screens show it
export function inUnit(v: number | null | undefined, unit: string): string {
  if (v === null || v === undefined) return '—'
  switch (unit) {
    case 'EUR': return money(v)
    case 'fraction': return `${(v * 100).toFixed(2)}%`
    case 'weighted units': return shortage(v)
    case 'count': return String(Math.round(v))
    case 'weeks': return v.toFixed(2)
    default: return n1.format(v)
  }
}

export function change(v: number | null | undefined, unit: string): string {
  if (v === null || v === undefined) return '—'
  const zero = unit === 'weighted units' || unit === 'units' ? Math.abs(v) <= QUANTITY_TOL : Math.abs(v) < 0.005
  if (zero) return '0'
  const text = unit === 'fraction' ? `${(v * 100).toFixed(2)} pts` : inUnit(Math.abs(v), unit)
  return `${v > 0 ? '+' : '−'}${text}`
}

// A table or field name in words: 'supply_contracts' -> 'Supply contracts'
export const human = (s: string) => s.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())
