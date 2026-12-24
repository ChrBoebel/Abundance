/** Offline export of timings and aggregate counts from a fixed live comparison. */
import { readFile } from 'node:fs/promises'
import { evaluationFromUnknown, metricsFromUnknown } from '../lib/research-records.ts'

const study = process.argv[2] ?? 'coding-assistants'
if (study !== 'coding-assistants' && study !== 'hybrid-work') throw Error('Unknown study')
const prefix = study === 'coding-assistants' ? '' : 'hybrid-work-'
const source = new URL(
  `../../backend/evals/results/live-${prefix}deepseek-v4.1-flash-1214.json`,
  import.meta.url,
)
const run = JSON.parse(await readFile(source, 'utf8'))
const metrics = metricsFromUnknown(run.metrics)
const evaluation = evaluationFromUnknown(run.evaluation)
if (
  !metrics?.operations ||
  (run.case ?? 'coding-assistants') !== study ||
  !evaluation?.claim_verification ||
  !evaluation.evidence_assessment ||
  metrics.model !== 'deepseek-v4.1-flash-1214' ||
  metrics.mode !== 'quick'
) {
  throw new Error('Expected a complete quick comparison trace with the reviewed model')
}
const total = evaluation.total_sources
const used = Math.round(run.evaluation.evidence_utilization * total)
const minimum = 0.25
if (
  !total ||
  used < 0 ||
  used > total ||
  used / total !== run.evaluation.evidence_utilization ||
  !Array.isArray(run.failed_checks) ||
  used / total < minimum !== run.failed_checks.includes('insufficient_evidence_utilization')
) {
  throw Error('Inconsistent source-use totals or changed threshold')
}
// No free-form keys, report content, identifiers, wall times or search strings.
metrics.stage_duration_ms = {}
process.stdout.write(JSON.stringify({ metrics, evaluation, sourceUse: { used, minimum } }, null, 2) + '\n')
