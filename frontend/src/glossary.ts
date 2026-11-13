import { useEffect, useState } from 'react'
import { api } from './api'

// Plain words for every metric (lead review): the same labels and explanations as the server's
// capstone/app/labels.py, fetched once and shared by every screen.
export interface GlossaryEntry { label: string; explain: string; better: 'lower' | 'higher' | null }
export interface Glossary { metrics: Record<string, GlossaryEntry>; terms: { term: string; explain: string }[] }

let cached: Promise<Glossary> | null = null

export function useGlossary() {
  const [g, setG] = useState<Glossary | null>(null)
  useEffect(() => {
    cached ??= api.get<Glossary>('/glossary').catch((e) => { cached = null; throw e })
    let live = true
    cached.then((d) => { if (live) setG(d) }).catch(() => {})
    return () => { live = false }
  }, [])
  const label = (name: string) => g?.metrics[name]?.label ?? name.replace(/_/g, ' ')
  const explain = (name: string) => g?.metrics[name]?.explain ?? ''
  return { glossary: g, label, explain }
}
