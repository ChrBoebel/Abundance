import { cleanMetadata } from './publication'
import { params, paperKey, type Paper, type Query } from './scholar'

export type Alert = { query: Query; ids: string[]; date: string; size: number }
export const alertKey = (query: Query) => params(query).toString()

function strings(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((part) => typeof part === 'string')
}

export function isSavedPaper(item: unknown): item is Paper {
  if (!item || typeof item !== 'object') return false
  const p = item as Partial<Paper>
  if (typeof p.url !== 'string') return false
  try {
    const url = new URL(p.url)
    if (url.protocol !== 'https:' || url.username || url.password) return false
  } catch {
    return false
  }
  return (
    typeof p.id === 'string' &&
    !!p.id &&
    typeof p.title === 'string' &&
    !!p.title.trim() &&
    typeof p.venue === 'string' &&
    typeof p.field === 'string' &&
    typeof p.doi === 'string' &&
    typeof p.source === 'string' &&
    Number.isInteger(p.year) &&
    (p.citations === null || Number.isSafeInteger(p.citations)) &&
    (p.openAccess === null || typeof p.openAccess === 'boolean') &&
    strings(p.authors) &&
    strings(p.keywords) &&
    (p.links === undefined || strings(p.links)) &&
    strings(p.references)
  )
}

export function isLocalAlert(item: unknown): item is Alert {
  if (!item || typeof item !== 'object') return false
  const a = item as Partial<Alert>
  const q = a.query
  return Boolean(
    q &&
    ['lexical', 'hybrid', 'semantic'].includes(q.method) &&
    ['relevance', 'year', 'citations'].includes(q.sort) &&
    typeof q.oa === 'boolean' &&
    typeof q.q === 'string' &&
    q.q.trim() &&
    q.q.length <= 256 &&
    typeof q.field === 'string' &&
    q.field.length <= 100 &&
    typeof q.since === 'string' &&
    (!q.since || /^\d{4}$/.test(q.since)) &&
    strings(a.ids) &&
    Number.isSafeInteger(a.size) &&
    typeof a.date === 'string' &&
    Number.isFinite(Date.parse(a.date)),
  )
}

// A damaged watch must not prevent restoration of a valid library (or vice versa).
export function restoreLibrary(storage: Pick<Storage, 'getItem'>) {
  let damaged = false
  function read<T>(key: string, valid: (value: unknown) => value is T, identity: (value: T) => string): T[] {
    try {
      const entries: unknown = JSON.parse(storage.getItem('abundance.' + key) || '[]')
      if (!Array.isArray(entries)) throw Error('Invalid collection')
      const data = new Map<string, T>()
      for (const entry of entries) {
        if (!valid(entry)) {
          damaged = true
          continue
        }
        const id = identity(entry)
        if (!data.has(id)) data.set(id, entry)
      }
      return [...data.values()]
    } catch {
      damaged = true
      return []
    }
  }
  const saved = read('library', isSavedPaper, paperKey).map(cleanMetadata)
  const alerts = read('alerts', isLocalAlert, (a) => alertKey(a.query))
  return { saved, alerts, damaged }
}
