/**
 * localStorage-based history CRUD for research entries.
 */

import {
  publicReportFromUnknown,
  metricsFromUnknown,
  evaluationFromUnknown,
  sourceFromUnknown,
} from './research-records'
import type { ResearchArchiveEntry } from './types'

const STORAGE_KEY = 'abundance_history'
const MAX_ENTRIES = 50

// Use the same allowlist on reads and writes. Private pair checks are
// restored exclusively through the authenticated research history API.
function localEntry(item: ResearchArchiveEntry): ResearchArchiveEntry {
  return {
    id: item.id,
    runId: typeof item.runId === 'string' ? item.runId : undefined,
    query: item.query,
    report: item.report,
    sources: Array.isArray(item.sources)
      ? item.sources.flatMap((source) => sourceFromUnknown(source) ?? [])
      : [],
    model: typeof item.model === 'string' ? item.model : 'unknown',
    createdAt: typeof item.createdAt === 'string' ? item.createdAt : '',
    structuredReport: publicReportFromUnknown(item.structuredReport) ?? undefined,
    metrics: metricsFromUnknown(item.metrics),
    evaluation: evaluationFromUnknown(item.evaluation),
  }
}

export function getHistory(): ResearchArchiveEntry[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const entries = JSON.parse(raw)
    if (!Array.isArray(entries)) return []
    return entries
      .filter(
        (item) =>
          item &&
          typeof item.id === 'string' &&
          typeof item.query === 'string' &&
          typeof item.report === 'string',
      )
      .map(localEntry)
  } catch {
    return []
  }
}

export function saveEntry(entry: ResearchArchiveEntry): void {
  try {
    const entries = getHistory()
    entries.unshift(localEntry(entry))
    if (entries.length > MAX_ENTRIES) {
      entries.length = MAX_ENTRIES
    }
    localStorage.setItem(STORAGE_KEY, JSON.stringify(entries))
  } catch {
    // localStorage full or unavailable — silently fail
  }
}

// Hiding is device-local. Keep the shared library intact for other readers.
const HIDDEN_KEY = 'abundance_hidden_runs'

export function hiddenRunIds(): string[] {
  try {
    const ids: unknown = JSON.parse(localStorage.getItem(HIDDEN_KEY) || '[]')
    return Array.isArray(ids) ? ids.filter((id) => typeof id === 'string') : []
  } catch {
    return []
  }
}

export function storeHiddenRunIds(ids: string[]): boolean {
  try {
    localStorage.setItem(HIDDEN_KEY, JSON.stringify(ids))
    return true
  } catch {
    return false
  }
}
