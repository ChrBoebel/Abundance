import type { ClaimCheck, PublicResearchReport } from '@/lib/types'

const verdicts = {
  supports: 'Stützt die Aussage',
  contradicts: 'Widerspricht der Aussage',
  insufficient: 'Beleg reicht nicht aus',
  unverifiable: 'Mit diesem Auszug nicht prüfbar',
}

/** Private diagnostic. The share, printed report and exports use only the public report. */
export function ClaimChecks({ report, checks }: { report: PublicResearchReport; checks: ClaimCheck[] }) {
  const evidence = new Map(report.evidence.map((source) => [source.id, source]))
  const claims = report.claims.filter((c) => c.evidence_ids.length)
  if (!claims.length) return null
  return (
    <section className="no-print mt-5 text-sm" aria-label="Prüfung je Quelle">
      <h3 className="font-semibold">Prüfung je Quelle</h3>
      <p className="my-2">
        Die KI prüft einzelne Textauszüge. Auch eine wörtliche Fundstelle kann missverständlich sein. Prüfe
        den Zusammenhang im Original. Diese Urteile bleiben im Arbeitsbereich.
      </p>
      <ol className="space-y-4">
        {claims.map((claim) => {
          const ids = [...new Set(claim.evidence_ids)]
          const matches = new Map(
            checks.filter((row) => row.claim_id === claim.id).map((row) => [row.evidence_id, row]),
          )
          return (
            <li key={claim.id} className="break-words border-t pt-3">
              <p className="font-medium">{claim.statement}</p>
              <p className="mb-1">
                {matches.size} von {ids.length} {ids.length === 1 ? 'Quelle' : 'Quellen'} geprüft
              </p>
              <ul className="space-y-1">
                {ids.map((id) => {
                  const source = evidence.get(id)!
                  const row = matches.get(id)
                  return (
                    <li key={id}>
                      <a href={source.url} target="_blank" rel="noopener noreferrer" className="underline">
                        {source.title || new URL(source.url).hostname}
                      </a>
                      {' · '}
                      <strong>{row ? verdicts[row.verdict] : 'Ungeprüft'}</strong>
                      {row?.has_exact_quote && ' · Wörtliche Fundstelle im Auszug'}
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
