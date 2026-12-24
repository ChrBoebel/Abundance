import { useState } from 'react'
import { evaluationFromUnknown, metricsFromUnknown, recordedRunFromUnknown } from '@/lib/research-records'
import { operations } from '@/lib/run-diagnostics'
import type { RunOperation } from '@/lib/types'
import coding from '@/lib/example-trace.json'
import hybrid from '@/lib/hybrid-trace.json'
import recorded from '@/lib/recorded-run.json'
import JointRun from './JointRun'
import { RecordedRun } from './RunDiagnostics'
import './insight.css'

const studies = [
  {
    key: 'coding-assistants',
    day: '23. Dezember 2026',
    question: 'Wie verändern KI-Assistenten die Bearbeitungszeit in der Softwareentwicklung?',
    trace: coding,
  },
  {
    key: 'hybrid-work',
    day: '24. Dezember 2026',
    question: 'Was ergaben zwei Tage Homeoffice bei Trip.com für Kündigungen und Leistungsbewertungen?',
    trace: hybrid,
  },
] as const

/** The recordings below come from the graph before the joint search. */
const names: Partial<Record<RunOperation['operation'], string>> = {
  'plan.create': 'Suchfragen planen',
  'evidence.search': 'Websuchen',
  'evidence.assess': 'Quellen einordnen',
  'report.synthesize': 'Bericht schreiben',
  'claim.verify': 'Aussagen prüfen',
}
// Stays empty until a real joint run has been recorded and compared with its originals.
const joint = recordedRunFromUnknown(recorded)

const seconds = (ms: number) => (ms / 1000).toLocaleString('de-DE', { maximumFractionDigits: 1 }) + ' s'

/** Neighbouring operations of one kind form one section of the thread. */
function sections(rows: RunOperation[]) {
  const list: { operation: RunOperation['operation']; from: number; to: number; count: number }[] = []
  for (const row of [...rows].sort((a, b) => a.start_ms - b.start_ms)) {
    const last = list.at(-1)
    const to = row.start_ms + row.duration_ms
    if (last?.operation === row.operation) {
      last.to = Math.max(last.to, to)
      last.count++
    } else list.push({ operation: row.operation, from: row.start_ms, to, count: 1 })
  }
  return list
}

/** Searching makes loops, checking runs to and fro, writing flows. Lengths are true to the measured time. */
function stitch(role: 'find' | 'check' | 'write', count: number, width: number, plan: boolean) {
  if (plan) return `M0 40H${width}`
  if (role === 'find') {
    const step = width / count
    let d = 'M0 40'
    for (let i = 0; i < count; i++) {
      const x = i * step
      d += `C${x + step * 0.95} 40 ${x + step * 0.95} 8 ${x + step / 2} 8S${x + step * 0.05} 40 ${x + step} 40`
    }
    return d
  }
  const waves = Math.max(2, Math.round(width / (role === 'check' ? 14 : 46)))
  const step = width / waves
  let d = 'M0 40'
  for (let i = 0; i < waves; i++) {
    const high = 40 + (i % 2 ? 1 : -1) * (role === 'check' ? 17 : 13)
    d +=
      role === 'check'
        ? `L${(i + 0.5) * step} ${high}L${(i + 1) * step} 40`
        : `Q${(i + 0.5) * step} ${high * 2 - 40} ${(i + 1) * step} 40`
  }
  return d
}

/** Real runs, recorded once. They show honestly what came out, including what failed. */
export default function RunInsight() {
  if (!joint) return <WebRuns title="Was echte Läufe ergeben haben" />
  return (
    <>
      <section className="wide insight" aria-labelledby="insight-title">
        <h2 className="headline" id="insight-title">
          Ein echter Lauf im Detail
        </h2>
        <p className="answersIntro insightLead">
          Katalog, Textstellen und Web haben gemeinsam gesucht. Du siehst alle gelesenen Quellen und das Urteil
          des Prüfmodells zu jeder Aussage. Der Wortlaut der Suchanfragen bleibt privat.
        </p>
        <JointRun run={joint} />
      </section>
      <WebRuns title="Frühere Läufe zum Vergleich" />
    </>
  )
}

function WebRuns({ title }: { title: string }) {
  const [index, setIndex] = useState(0)
  const { key, day, question, trace } = studies[index]
  const metrics = metricsFromUnknown(trace.metrics)
  const evaluation = evaluationFromUnknown(trace.evaluation)
  const check = evaluation?.claim_verification
  if (!metrics?.operations?.length || !evaluation || !check) return null
  const parts = sections(metrics.operations)
  const open = check.claim_count - check.supported_claim_count
  return (
    <section className="wide insight" aria-labelledby="web-runs-title">
      <h2 className="headline" id="web-runs-title">
        {title}
      </h2>
      <p className="answersIntro">
        Aufgezeichnet, bevor Katalog, Textstellen und Web zusammengelegt wurden. Diese Läufe suchten nur im
        Web.
      </p>
      <div className="answersPick" role="group" aria-label="Aufgezeichneten Lauf wählen">
        {studies.map((study, i) => (
          <button
            key={study.key}
            className="btn small wrap"
            aria-pressed={i === index}
            onClick={() => setIndex(i)}
          >
            {study.question}
          </button>
        ))}
      </div>
      <div className="insightRun webRun" key={key}>
        <h3 className="sr-only">{question}</h3>
        <ol aria-label="Ablauf nach gemessener Zeit">
          {parts.map((part) => {
            const share = (100 * (part.to - part.from)) / metrics.duration_ms
            const width = share * 11
            const { role } = operations[part.operation]
            return (
              <li key={part.operation} data-role={role} style={{ flexGrow: share }}>
                <svg viewBox={`0 0 ${width} 80`} preserveAspectRatio="none" aria-hidden="true">
                  <path
                    className="thread"
                    pathLength={1}
                    d={stitch(role, part.count, width, part.operation === 'plan.create')}
                  />
                </svg>
                <b>
                  {part.count > 1 && part.count + ' '}
                  {names[part.operation] ?? operations[part.operation].label}
                </b>
                <span>{seconds(part.to - part.from)}</span>
              </li>
            )
          })}
        </ol>
        <div className="insightEnd">
          <p>
            {evaluation.total_sources} Quellen gefunden, {trace.sourceUse.used} davon zitiert. Von{' '}
            {check.claim_count} Aussagen {check.supported_claim_count === 1 ? 'war' : 'waren'}{' '}
            {check.supported_claim_count} durch die Quelle gestützt
            {check.insufficient_claim_count > 0 &&
              `, bei ${check.insufficient_claim_count} reichten die Belege nicht`}
            {check.unverifiable_claim_count > 0 &&
              `, ${check.unverifiable_claim_count} blieben ungeprüft oder waren nicht prüfbar`}
            .
          </p>
          <div className="insightClaims" aria-hidden="true">
            {Array.from({ length: check.claim_count }, (_, i) => (
              <i key={i} data-open={i >= check.claim_count - open || undefined} />
            ))}
          </div>
        </div>
        <footer>
          <ul className="facts">
            <li>Lauf vom {day}</li>
            <li>{seconds(metrics.duration_ms)}</li>
            {metrics.usage.cost_usd != null && (
              <li>
                {metrics.usage.cost_usd.toLocaleString('de-DE', { maximumFractionDigits: 4 })} USD
                Modellkosten, ohne Websuche
              </li>
            )}
          </ul>
          <RecordedRun study={key} />
        </footer>
      </div>
    </section>
  )
}
