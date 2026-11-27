import { useRef, type ReactNode } from 'react'
import { runStatus } from './plain'

// A run's state in plain words (CAP-F-025), coloured the same way as the server pages: a stale,
// failed or unproven result never looks current or best. The exact label and what it means are
// in the tooltip and read out by screen readers.
export function RunTag({ label }: { label: string }) {
  const s = runStatus(label)
  return <span className={`tag ${s.kind}`} title={s.explain}>{s.text}<span className="sr-only"> ({s.explain})</span></span>
}

export function ErrorBanner({ message }: { message: string }) {
  return <div aria-live="polite">{message && <p className="banner error" role="alert">{message}</p>}</div>
}

// "Download CSV" for the table inside (lead review: every results table can be exported).
// It saves what the table shows, row by row, so the file matches the screen. The UTF-8 BOM
// makes Excel read the arrows and accents correctly.
export function ExportTable({ filename, children }: { filename: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)

  function download() {
    const table = ref.current?.querySelector('table')
    if (!table) return
    const cell = (c: Element) => {
      const text = (c.textContent ?? '').replace(/\s+/g, ' ').trim()
      return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
    }
    const rows = [...table.querySelectorAll('tr')].map((tr) => [...tr.querySelectorAll('th, td')].map(cell).join(','))
    const blob = new Blob(['﻿' + rows.join('\r\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${filename.replace(/[^\w.@-]+/g, '_')}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="export-table" ref={ref}>
      <button type="button" className="secondary small" onClick={download}>Download CSV</button>
      {children}
    </div>
  )
}
