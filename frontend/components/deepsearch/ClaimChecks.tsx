import type { ClaimCheck, PublicResearchReport } from '@/lib/types'
import { foundBy } from './TrackLanes'
import Verdict, { ClaimCaveat, verdictNote } from './Verdict'

/** Private diagnostic. The share, printed report and exports use only the public report. */
export function ClaimChecks({ report, checks }: { report: PublicResearchReport; checks: ClaimCheck[] }) {
  const evidence = new Map(report.evidence.map((source) => [source.id, source]))
  const claims = report.claims.filter((c) => c.evidence_ids.length)
  if (!claims.length) return null
  return (
    <section className="no-print pairChecks" aria-label="Prüfung je Quelle">
      <h3>Prüfung je Quelle</h3>
      <p>{verdictNote}</p>
      <ol>
        {claims.map((claim) => {
          const ids = [...new Set(claim.evidence_ids)]
          const matches = new Map(
            checks.filter((row) => row.claim_id === claim.id).map((row) => [row.evidence_id, row]),
          )
          return (
            <li key={claim.id}>
              <b>{claim.statement}</b>
              <ClaimCaveat claim={claim} />
              <p>
                {matches.size} von {ids.length} {ids.length === 1 ? 'Quelle' : 'Quellen'} geprüft
              </p>
              <ul>
                {ids.map((id) => {
                  const source = evidence.get(id)
                  if (!source) return null
                  const row = matches.get(id)
                  return (
                    <li key={id}>
                      <a href={source.url} target="_blank" rel="noopener noreferrer">
                        {source.title || new URL(source.url).hostname}
                      </a>
                      <small>
                        <Verdict verdict={row?.verdict ?? 'not_checked'} />
                        {[row?.has_exact_quote && 'Zitat im Text gefunden', foundBy(source.origins)]
                          .filter(Boolean)
                          .join(' · ')}
                      </small>
                    </li>
                  )
                })}
              </ul>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
