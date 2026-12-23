'use client'

import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { reviewCoverage } from '@/lib/run-diagnostics'
import { MODEL_DISPLAY_NAMES } from '@/lib/model-catalog'
import { asMarkdown, confidence } from '@/lib/report'
import SafeMarkdown from '@/components/SafeMarkdown'
import type { ResearchArchiveEntry } from '@/lib/types'

function metric(value: number | undefined, suffix = ''): string {
  return value === undefined ? '–' : `${value.toLocaleString('de-DE')}${suffix}`
}

function ComparisonColumn({ entry }: { entry: ResearchArchiveEntry }) {
  const report = entry.structuredReport
  const review = entry.evaluation?.claim_verification
  return (
    <section className="min-w-0 rounded-xl border p-4" style={{ borderColor: 'hsl(var(--border))' }}>
      <p className="text-sm text-[var(--report-accent)] mb-2">
        {MODEL_DISPLAY_NAMES[entry.model] ?? entry.model} ·{' '}
        {new Date(entry.createdAt).toLocaleString('de-DE')}
      </p>
      <h3 className="text-lg font-semibold">{report?.title || entry.query}</h3>
      <dl className="my-4 grid grid-cols-2 gap-2 text-sm">
        <div>
          <dt className="opacity-60">Konfidenz</dt>
          <dd>{report ? confidence[report.confidence] : '–'}</dd>
        </div>
        <div>
          <dt className="opacity-60">Quellen</dt>
          <dd>{metric(report?.evidence.length)}</dd>
        </div>
        <div>
          <dt className="opacity-60">Gegenbeleg-Quote</dt>
          <dd>
            {metric(
              entry.evaluation ? Math.round(entry.evaluation.challenged_claim_ratio * 100) : undefined,
              ' %',
            )}
          </dd>
        </div>
        <div>
          <dt className="opacity-60">Dauer</dt>
          <dd>{metric(entry.metrics ? Math.round(entry.metrics.duration_ms / 1000) : undefined, ' s')}</dd>
        </div>
        <div>
          <dt className="opacity-60">Tokens</dt>
          <dd>{metric(entry.metrics?.usage.total_tokens)}</dd>
        </div>
        <div>
          <dt className="opacity-60">Kosten</dt>
          <dd>
            {entry.metrics?.usage.cost_usd == null ? '–' : `$${entry.metrics.usage.cost_usd.toFixed(4)}`}
          </dd>
        </div>
        {review && (
          <div className="col-span-2">
            <dt className="opacity-60">Separate KI-Prüfung</dt>
            <dd>
              {reviewCoverage(review)}
              {review.verified_claim_count > 0 && (
                <> · {review.supported_claim_count} als gestützt bewertet</>
              )}
            </dd>
          </div>
        )}
      </dl>
      <div
        className="markdown-content max-h-[52vh] overflow-y-auto border-t pt-3"
        style={{ borderColor: 'hsl(var(--border))' }}
      >
        <SafeMarkdown>{report ? asMarkdown(report) : entry.report}</SafeMarkdown>
      </div>
    </section>
  )
}

export default function ReportComparison({
  entries,
  onClose,
}: {
  entries: ResearchArchiveEntry[]
  onClose: () => void
}) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [leftId, setLeftId] = useState(entries[0]?.id)
  const [rightId, setRightId] = useState(entries[1]?.id)
  useEffect(() => {
    dialogRef.current?.showModal()
  }, [])

  const left = entries.find((entry) => entry.id === leftId) ?? entries[0]
  const right =
    entries.find((entry) => entry.id === rightId && entry !== left) ?? entries.find((entry) => entry !== left)
  const differentQuestions = left && right && left.query.trim() !== right.query.trim()
  const urls = new Set(left?.structuredReport?.evidence.map((item) => item.url))
  const shared = right?.structuredReport?.evidence.filter((item) => urls.has(item.url)).length

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="comparison-title"
      onClose={onClose}
      className="comparison-dialog w-[min(96vw,1280px)] max-w-none rounded-2xl border p-0 backdrop:bg-black/70"
      style={{
        background: 'hsl(var(--card))',
        color: 'hsl(var(--foreground))',
        borderColor: 'hsl(var(--border))',
      }}
    >
      <div
        className="flex items-center justify-between border-b p-4"
        style={{ borderColor: 'hsl(var(--border))' }}
      >
        <div>
          <h2 id="comparison-title" className="text-xl font-semibold">
            Synthesen vergleichen
          </h2>
          <p className="text-sm opacity-60">Qualitätswerte und Berichte nebeneinander prüfen.</p>
        </div>
        <button
          type="button"
          onClick={() => dialogRef.current?.close()}
          className="action-button"
          aria-label="Vergleich schließen"
        >
          <X className="h-5 w-5" />
        </button>
      </div>
      <div className="max-h-[88vh] overflow-y-auto p-4">
        <div className="mb-4 grid gap-3 md:grid-cols-2">
          {[
            { value: left?.id, set: setLeftId, swap: setRightId, other: right?.id, label: 'Linker Bericht' },
            { value: right?.id, set: setRightId, swap: setLeftId, other: left?.id, label: 'Rechter Bericht' },
          ].map((control) => (
            <label key={control.label} className="text-sm font-medium">
              {control.label}
              <select
                value={control.value}
                onChange={(event) => {
                  if (control.value && event.target.value === control.other) control.swap(control.value)
                  control.set(event.target.value)
                }}
                className="mt-1 w-full rounded-lg border bg-transparent p-2"
                style={{ borderColor: 'hsl(var(--border))' }}
              >
                {entries.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {MODEL_DISPLAY_NAMES[entry.model] ?? entry.model} ·{' '}
                    {new Date(entry.createdAt).toLocaleString('de-DE')} · {entry.query}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
        {left?.structuredReport && shared !== undefined && (
          <p className="mb-4 text-sm">
            {shared === 1 ? 'Eine gemeinsame Quelle' : shared + ' gemeinsame Quellen'} anhand identischer
            URLs. Die Berichte können daraus unterschiedliche Schlüsse ziehen.
          </p>
        )}
        {differentQuestions && (
          <p role="note" className="mb-4 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
            Die Forschungsfragen unterscheiden sich. Kennzahlen sind deshalb nur eingeschränkt direkt
            vergleichbar.
          </p>
        )}
        {left && right && (
          <div className="grid gap-4 lg:grid-cols-2">
            <ComparisonColumn entry={left} />
            <ComparisonColumn entry={right} />
          </div>
        )}
      </div>
    </dialog>
  )
}
