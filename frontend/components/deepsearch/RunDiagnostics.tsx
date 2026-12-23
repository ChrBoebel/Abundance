'use client'

import { useRef, type CSSProperties } from 'react'
import { Activity, ArrowUpRight, ChevronRight, X } from 'lucide-react'
import type { ClaimVerification, ReportEvaluation, RunMetrics } from '@/lib/types'
import { roles, reviewCoverage, timeline } from '@/lib/run-diagnostics'
import { MODEL_DISPLAY_NAMES } from '@/lib/model-catalog'
import { evaluationFromUnknown, metricsFromUnknown } from '@/lib/research-records'
import example from '@/lib/example-trace.json'

const measured = metricsFromUnknown(example.metrics)
const verdicts = evaluationFromUnknown(example.evaluation)

function ClaimReview({ review }: { review: ClaimVerification }) {
  const measured = review.status === 'complete' || review.status === 'partial'
  const groups = [
    { verdict: 'supports', label: 'gestützt', value: review.supported_claim_count },
    { verdict: 'insufficient', label: 'unzureichend belegt', value: review.insufficient_claim_count },
    { verdict: 'contradicts', label: 'widersprochen', value: review.contradicted_claim_count },
    {
      verdict: 'unverifiable',
      label: 'ungeprüft oder nicht prüfbar',
      value: review.unverifiable_claim_count,
    },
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
            Das Prüfmodell vergleicht Aussagen mit zitierten Texten. Auch eine passende Quelle kann Fehler
            enthalten. Diese Prüfung ändert den Bericht nicht.
          </p>
        </>
      )}
    </>
  )
}

export function RunDiagnostics({
  metrics,
  evaluation,
}: {
  metrics: RunMetrics
  evaluation?: ReportEvaluation
}) {
  const trace = timeline(metrics)
  const assessment = evaluation?.evidence_assessment
  const check = evaluation?.claim_verification
  const usage = metrics.usage
  return (
    <div className="run">
      {trace && (
        <>
          {trace.checks > 0 && (
            <p className="runLead">
              <strong>{trace.checks} %</strong> der Laufzeit entfielen auf die Prüfung von Quellen und
              Aussagen.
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
                    {roles[s.role]} · {s.time}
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
            {trace.spans.map((op, i) => (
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
              <> · {Math.round(evaluation.claim_evidence_coverage * 100)} % der Aussagen mit Quelle</>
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
            ? 'unbekannt'
            : usage.cost_usd.toLocaleString('de-DE', { maximumFractionDigits: 6 }) + ' USD'}
        </span>
      </div>
    </div>
  )
}

export function RecordedRun() {
  const dialog = useRef<HTMLDialogElement>(null)
  if (!measured || !verdicts) return null
  return (
    <>
      <button
        className="nextStep runReplay"
        type="button"
        aria-label="Live-Test ansehen"
        onClick={() => dialog.current?.showModal()}
      >
        <Activity />
        <span>
          Live-Test ansehen<small>DeepSearch · Aufzeichnung</small>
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
          Aufzeichnung vom 23. Dezember 2026 · Wie verändern KI-Assistenten die Bearbeitungszeit in der
          Softwareentwicklung?
        </p>
        <p>
          Dieser Lauf ist von der redaktionellen Beispielanalyse getrennt. Es startet keine neue Recherche.
        </p>
        <RunDiagnostics metrics={measured} evaluation={verdicts} />
        <div className="runGate">
          <h3>Qualitätsgrenze verfehlt</h3>
          <p>
            Der Bericht zitierte zwei von neun Quellen (22,2 %). Der Test verlangt mindestens 25 %. Die Zahl
            der Zitate allein sagt wenig über die Richtigkeit einer Aussage aus.
          </p>
        </div>
        <a
          href="https://github.com/ChrBoebel/Abundance/blob/main/docs/live.md"
          target="_blank"
          rel="noreferrer"
        >
          Messwerte und Grenzen <ArrowUpRight size={15} />
        </a>
      </dialog>
    </>
  )
}
