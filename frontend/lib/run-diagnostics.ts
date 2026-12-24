import type { ClaimVerification, OperationName, RunMetrics, RunOperation } from './types'

export const operations = {
  'plan.create': { role: 'find', label: 'Suchplan' },
  'evidence.search': { role: 'find', label: 'Websuche' },
  'evidence.open': { role: 'find', label: 'Original öffnen' },
  'works.screen': { role: 'find', label: 'Titel auswählen' },
  'evidence.read': { role: 'check', label: 'Quelle lesen' },
  'evidence.reread': { role: 'check', label: 'Quelle erneut lesen' },
  'evidence.gaps': { role: 'check', label: 'Lückenprüfung' },
  'claims.compose': { role: 'write', label: 'Aussagen formulieren' },
  'claims.units': { role: 'write', label: 'Einheiten korrigieren' },
  'claims.repair': { role: 'write', label: 'Aussagen nachbessern' },
  'report.write': { role: 'write', label: 'Bericht schreiben' },
  'evidence.assess': { role: 'check', label: 'Quellenprüfung' },
  'report.synthesize': { role: 'write', label: 'Synthese' },
  'claim.verify': { role: 'check', label: 'Aussagenprüfung' },
} as const satisfies Record<OperationName, { role: 'find' | 'check' | 'write'; label: string }>

// Runs before the joint search asked the web in every search step.
const joint: ReadonlySet<OperationName> = new Set<OperationName>([
  'evidence.open',
  'works.screen',
  'evidence.read',
  'evidence.reread',
  'evidence.gaps',
  'claims.compose',
  'claims.units',
  'claims.repair',
  'report.write',
])

export const roles = { find: 'Finden', check: 'Prüfen', write: 'Schreiben' } as const
export const roleKeys = Object.keys(roles) as (keyof typeof roles)[]

export function reviewCoverage(check?: ClaimVerification) {
  if (!check) return ''
  if (check.status === 'disabled') return 'Aussagenprüfung deaktiviert'
  if (check.status === 'unavailable') return 'Aussagenprüfung nicht verfügbar'
  if (!check.claim_count) return 'Keine Aussagen zur Prüfung'
  const coverage = check.verified_claim_count + ' von ' + check.claim_count
  return coverage + (check.claim_count === 1 ? ' Aussage geprüft' : ' Aussagen geprüft')
}

function seconds(value: number) {
  const ms = value > 0 && value < 100
  return (
    (ms ? value : value / 1000).toLocaleString('de-DE', { maximumFractionDigits: 1 }) + (ms ? ' ms' : ' s')
  )
}

// Parallel search spans represent overlapping wall time. Merge within each
// role before measuring duration. A stacked total would mislead when roles
// themselves overlap, so the timeline is used alone in that case.
function occupied(rows: RunOperation[], duration: number) {
  let total = 0
  let end = 0
  for (const row of rows) {
    const next = Math.min(row.start_ms + row.duration_ms, duration)
    total += Math.max(0, next - Math.max(row.start_ms, end))
    end = Math.max(end, next)
  }
  return total
}

export function timeline(metrics: RunMetrics) {
  const duration = metrics.duration_ms
  const rows = metrics.operations?.slice().sort((a, b) => a.start_ms - b.start_ms) ?? []
  if (!duration || !rows.length) return undefined
  const elapsed = (role: keyof typeof roles) =>
    occupied(
      rows.filter((row) => operations[row.operation].role === role),
      duration,
    )
  const totals = { find: elapsed('find'), check: elapsed('check'), write: elapsed('write') }
  const disjoint = totals.find + totals.write + totals.check === occupied(rows, duration)
  const fraction = (ms: number) => Math.min(100, (ms / duration) * 100)
  const digits = 10 ** Math.floor(Math.log10(duration / 5))
  const step = ([1, 1.5, 2, 2.5, 3, 5, 10].find((n) => digits * n * 5 >= duration) ?? 10) * digits
  const ticks = Array.from({ length: Math.floor(duration / step + 0.02) + 1 }, (_, i) => ({
    label: seconds(i * step),
    position: fraction(i * step),
  }))
  const searchLabel = rows.some((row) => joint.has(row.operation)) ? 'Suche' : operations['evidence.search'].label
  const seen = new Map<OperationName, number>()
  const repeated = (name: OperationName) =>
    name === 'evidence.search' || rows.filter((row) => row.operation === name).length > 1
  return {
    checks: Math.round(fraction(totals.check)),
    shares: disjoint
      ? roleKeys.map((role) => ({ role, share: fraction(totals[role]), time: seconds(totals[role]) }))
      : [],
    ticks,
    spans: rows.map((row) => {
      const { role } = operations[row.operation]
      const label = row.operation === 'evidence.search' ? searchLabel : operations[row.operation].label
      const place = (seen.get(row.operation) ?? 0) + 1
      seen.set(row.operation, place)
      return {
        label: label + (repeated(row.operation) ? ' ' + place : ''),
        role,
        outcome: row.outcome,
        time: seconds(row.duration_ms),
        start: seconds(row.start_ms),
        left: fraction(row.start_ms),
        width: Math.min(fraction(row.duration_ms), 100 - fraction(row.start_ms)),
      }
    }),
  }
}
