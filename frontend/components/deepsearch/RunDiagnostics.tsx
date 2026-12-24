'use client'

import { useRef, type CSSProperties } from 'react'
import { Activity, ArrowUpRight, ChevronRight, X } from 'lucide-react'
import type {
  ClaimVerification,
  CorpusSearch,
  OperationName,
  ReportEvaluation,
  RunMetrics,
} from '@/lib/types'
import { operations, roles, reviewCoverage, timeline } from '@/lib/run-diagnostics'
import { MODEL_DISPLAY_NAMES } from '@/lib/model-catalog'
import { evaluationFromUnknown, metricsFromUnknown } from '@/lib/research-records'
import example from '@/lib/example-trace.json'
import hybrid from '@/lib/hybrid-trace.json'

const corpusSearches: Record<CorpusSearch, string> = {
  words: 'nur Wortsuche',
  'local-vectors': 'mit lokalen Vektoren',
  'openrouter-vectors': 'mit Vektoren über OpenRouter',
}

function embeddingCost(cost: number | null | undefined) {
  if (cost == null) return 'unbekannt'
  // A known price must not look free after rounding.
  if (cost > 0 && cost < 1e-8) return 'unter 0,00000001 USD'
  return cost.toLocaleString('de-DE', { maximumFractionDigits: 8 }) + ' USD'
}

function ClaimReview({ review }: { review: ClaimVerification }) {
  const measured = review.status === 'complete' || review.status === 'partial'
  const unchecked =
    review.claim_count > 0 && (review.status === 'disabled' || review.status === 'unavailable')
  // Newer runs tell a missing answer apart from a source that cannot decide the claim.
  const silent = review.not_checked_claim_count
  const groups = [
    { verdict: 'supports', label: 'gestützt', value: review.supported_claim_count },
    { verdict: 'insufficient', label: 'unzureichend belegt', value: review.insufficient_claim_count },
    { verdict: 'contradicts', label: 'widersprochen', value: review.contradicted_claim_count },
    {
      verdict: 'unverifiable',
      label: silent === undefined ? 'ungeprüft oder nicht prüfbar' : 'nicht prüfbar',
      value: review.unverifiable_claim_count - (silent ?? 0),
    },
    { verdict: 'not_checked', label: 'ohne Prüfergebnis', value: silent ?? 0 },
  ].filter((g) => g.value > 0)
  return (
    <>
      <p>
        {reviewCoverage(review)}
        {measured && review.pair_count > 0 && (
          <>
            {' '}
            · {review.verified_pair_count} von {review.pair_count} Belegpaaren geprüft
          </>
        )}
      </p>
      {unchecked && (
        <p className="runNote">Zitiert heißt nicht bestätigt. Prüfe die Aussagen in den Quellen.</p>
      )}
      {measured && groups.length > 0 && (
        <>
          {review.claim_count <= 80 && (
            <div className="runClaims" aria-hidden="true">
              {groups.flatMap((g) =>
                Array.from({ length: g.value }, (_, i) => (
                  <i data-verdict={g.verdict} key={g.verdict + '-' + i} />
                )),
              )}
            </div>
          )}
          <p className="runOutcome">{groups.map((g) => g.value + ' ' + g.label).join(' · ')}</p>
          <p className="runNote">
            Ein KI-Modell vergleicht die Aussagen mit den gelesenen Texten. Seine Urteile können falsch sein,
            ebenso die Quellen.{' '}
            {silent === undefined
              ? 'Diese Prüfung ändert den Bericht nicht.'
              : 'Nur gestützte Aussagen tragen das Kurzfazit.'}
          </p>
        </>
      )}
    </>
  )
}

/** Joint runs contain dozens of parallel calls. Each kind of work then shares one row. */
function grouped(metrics: RunMetrics) {
  const rows = new Map<
    string,
    { label: string; role: string; failed: number; end: number; busy: number; bars: [number, number][] }
  >()
  const share = (ms: number) => Math.min(100, (100 * ms) / metrics.duration_ms)
  for (const { operation, start_ms, duration_ms, outcome } of [...(metrics.operations ?? [])].sort(
    (a, b) => a.start_ms - b.start_ms,
  )) {
    const { role } = operations[operation]
    // Catalogue, passages and web search side by side, so the name must not single out one of them.
    const label = operation === 'evidence.search' ? 'Suche' : operations[operation].label
    const row = rows.get(operation) ?? { label, role, failed: 0, end: 0, busy: 0, bars: [] }
    const end = start_ms + duration_ms
    // Parallel calls overlap, so only the covered time counts.
    row.busy += Math.max(0, end - Math.max(start_ms, row.end))
    row.end = Math.max(row.end, end)
    row.failed += Number(outcome === 'failed')
    row.bars.push([share(start_ms), Math.min(share(duration_ms), 100 - share(start_ms))])
    rows.set(operation, row)
  }
  return [...rows.values()]
}

export function RunDiagnostics({
  metrics,
  evaluation,
}: {
  metrics: RunMetrics
  evaluation?: ReportEvaluation
}) {
  const trace = timeline(metrics)
  // Only the joint search reads its sources one by one.
  const many = metrics.operations?.some((row) => row.operation === 'evidence.read') ?? false
  const assessment = evaluation?.evidence_assessment
  const check = evaluation?.claim_verification
  const usage = metrics.usage
  const embedding = metrics.embedding_usage
  const web = metrics.web_usage
  const ran = (name: OperationName) => metrics.operations?.some((row) => row.operation === name) ?? false
  // Reading a source is not the same as checking a claim, so the text names only what really happened.
  const verified = ran('claim.verify')
  const reading = many
    ? 'das Lesen und Auswerten der Quellen'
    : ran('evidence.assess')
      ? 'die Einordnung der Quellen'
      : ''
  const checking = [reading, verified && 'die Prüfung der Aussagen'].filter(Boolean).join(' und ')
  const roleName = (role: keyof typeof roles) =>
    role !== 'check'
      ? roles[role]
      : !verified
        ? many
          ? 'Lesen'
          : 'Einordnen'
        : many
          ? 'Lesen und Prüfen'
          : roles.check
  return (
    <div className="run">
      {trace && (
        <>
          {trace.checks > 0 && (
            <p className="runLead">
              <strong>{trace.checks} %</strong> der Laufzeit entfielen auf {checking}.
              {!verified && ' Die Aussagen wurden nicht geprüft.'}
            </p>
          )}
          {trace.shares.length > 0 && (
            <>
              <div className="runShares" aria-hidden="true">
                {trace.shares.map((s) => (
                  <span key={s.role} data-role={s.role} style={{ width: s.share + '%' }} />
                ))}
              </div>
              <div className="runLegend">
                {trace.shares.map((s) => (
                  <span key={s.role} data-role={s.role}>
                    {roleName(s.role)} · {s.time}
                  </span>
                ))}
              </div>
            </>
          )}
          <div className="runAxis" aria-hidden="true">
            {trace.ticks.map((t) => (
              <span key={t.position} style={{ left: t.position + '%' }}>
                {t.label}
              </span>
            ))}
          </div>
          <ol className="runRows" aria-label="Zeitlicher Ablauf">
            {many &&
              grouped(metrics).map((row) => (
                <li data-role={row.role} key={row.label}>
                  <span>
                    {row.label}
                    {row.bars.length > 1 && ` · ${row.bars.length}`}
                    {row.failed > 0 && <strong> · {row.failed} fehlgeschlagen</strong>}
                  </span>
                  <span className="runBar runBars" aria-hidden="true">
                    {row.bars.map(([left, width], i) => (
                      <i key={i} style={{ left: left + '%', width: `max(3px, ${width}%)` }} />
                    ))}
                  </span>
                  <span>{(row.busy / 1000).toLocaleString('de-DE', { maximumFractionDigits: 1 })} s</span>
                </li>
              ))}
            {!many &&
              trace.spans.map((op, i) => (
                <li data-role={op.role} data-outcome={op.outcome} key={i}>
                  <span>
                    {op.label}
                    {op.outcome === 'failed' && <strong> · fehlgeschlagen</strong>}
                  </span>
                  <span
                    className="runBar"
                    style={{ '--start': op.left + '%', '--length': op.width + '%' } as CSSProperties}
                  >
                    <span className="sr-only">Beginn nach {op.start}, Dauer </span>
                  </span>
                  <span>{op.time}</span>
                </li>
              ))}
          </ol>
        </>
      )}
      {evaluation && (
        <div className="runEvaluation">
          <h3>Quellen und Aussagen</h3>
          <p>
            {evaluation.total_sources} Quellen
            {assessment && (
              <>
                {' '}
                ·{' '}
                {assessment.status === 'disabled'
                  ? 'Quellenprüfung deaktiviert'
                  : assessment.status === 'unavailable'
                    ? 'Quellenprüfung nicht verfügbar'
                    : assessment.assessed_count + ' eingeordnet'}
              </>
            )}
            {evaluation.total_claims > 0 && (
              <>
                {' '}
                · {Math.round(evaluation.claim_evidence_coverage * 100)} % der Aussagen mit zitierter Quelle
              </>
            )}
          </p>
          {check && <ClaimReview review={check} />}
        </div>
      )}
      <div className="runFoot">
        <span>{MODEL_DISPLAY_NAMES[metrics.model] ?? metrics.model}</span>
        <span>{(metrics.duration_ms / 1000).toLocaleString('de-DE', { maximumFractionDigits: 2 })} s</span>
        <span>{usage.total_tokens.toLocaleString('de-DE')} Tokens</span>
        <span>
          Modellkosten ohne Tavily ·{' '}
          {usage.cost_usd == null
            ? usage.model_calls && usage.priced_calls != null
              ? `unbekannt (Preise für ${usage.priced_calls} von ${usage.model_calls} Aufrufen)`
              : 'unbekannt'
            : usage.cost_usd.toLocaleString('de-DE', { maximumFractionDigits: 6 }) + ' USD'}
        </span>
        {web && (
          <span>
            Websuche ·{web.unreported_calls > 0 && ' mindestens'} {web.credits.toLocaleString('de-DE')}{' '}
            Credits, eigene Abrechnung
          </span>
        )}
        {web && web.failed_calls > 0 && (
          <span>
            {web.failed_calls} von {web.search_calls + web.extract_calls} Web-Aufrufen fehlgeschlagen
          </span>
        )}
        {web && web.fallback_searches > 0 && (
          <span>
            {web.fallback_searches} {web.fallback_searches === 1 ? 'Ersatzsuche' : 'Ersatzsuchen'} im Web
          </span>
        )}
        {embedding && embedding.model_calls !== 0 && (
          <span>davon OpenRouter-Embeddings · {embeddingCost(embedding.cost_usd)}</span>
        )}
        {metrics.corpus_search && <span>Lokale Belegsuche · {corpusSearches[metrics.corpus_search]}</span>}
      </div>
    </div>
  )
}

export function RecordedRun({
  study = 'coding-assistants',
}: {
  study?: 'coding-assistants' | 'hybrid-work'
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const isHybrid = study === 'hybrid-work'
  const recording = isHybrid ? hybrid : example
  const measured = metricsFromUnknown(recording.metrics)
  const verdicts = evaluationFromUnknown(recording.evaluation)
  if (!measured || !verdicts?.total_sources) return null
  const { used, minimum } = recording.sourceUse
  const share = used / verdicts.total_sources
  const percentage = (ratio: number) =>
    ratio.toLocaleString('de-DE', { style: 'percent', maximumFractionDigits: 1 })
  return (
    <>
      <button className="nextStep runReplay" type="button" onClick={() => dialog.current?.showModal()}>
        <Activity />
        <span>
          Live-Test ansehen <small>DeepSearch · Aufzeichnung</small>
        </span>
        <ChevronRight />
      </button>
      <dialog ref={dialog} className="reportDialog runDialog" aria-label="Aufgezeichneter DeepSearch-Test">
        <button
          className="close"
          type="button"
          aria-label="Schließen"
          onClick={() => dialog.current?.close()}
        >
          <X />
        </button>
        <h2>DeepSearch im Test</h2>
        <p>
          {isHybrid
            ? 'Aufzeichnung vom 24. Dezember 2026 · Was ergaben zwei Tage Homeoffice bei Trip.com für Kündigungen und Leistungsbewertungen?'
            : 'Aufzeichnung vom 23. Dezember 2026 · Wie verändern KI-Assistenten die Bearbeitungszeit in der Softwareentwicklung?'}
        </p>
        <p>
          Dieser Lauf ist von der redaktionellen Beispielanalyse getrennt. Es startet keine neue Recherche.
        </p>
        <RunDiagnostics metrics={measured} evaluation={verdicts} />
        <div className="runGate">
          <h3>{share < minimum ? 'Qualitätsgrenze verfehlt' : 'Mindestanteil zitierter Quellen erreicht'}</h3>
          <p>
            Der Bericht zitierte {used} von {verdicts.total_sources} Quellen ({percentage(share)}). Der Test
            verlangt mindestens {percentage(minimum)}. Die Zahl der Zitate allein sagt wenig über die
            Richtigkeit einer Aussage aus.
          </p>
        </div>
        <a
          href={
            'https://github.com/ChrBoebel/Abundance/blob/main/docs/live.md' + (isHybrid ? '#hybrid-work' : '')
          }
          target="_blank"
          rel="noreferrer"
        >
          Messwerte und Grenzen <ArrowUpRight size={15} />
        </a>
      </dialog>
    </>
  )
}
