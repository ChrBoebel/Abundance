/** Offline export of timings and aggregate counts for the coding-assistant example. */
import { readFile } from 'node:fs/promises'
import { evaluationFromUnknown, metricsFromUnknown } from '../lib/research-records.ts'

const source = new URL('../../backend/evals/results/live-deepseek-v4.1-flash-1214.json', import.meta.url)
const run = JSON.parse(await readFile(source, 'utf8'))
const metrics = metricsFromUnknown(run.metrics)
const evaluation = evaluationFromUnknown(run.evaluation)
if (
  !metrics?.operations ||
  !evaluation?.claim_verification ||
  !evaluation.evidence_assessment ||
  metrics.model !== 'deepseek-v4.1-flash-1214' ||
  metrics.mode !== 'quick'
) {
  throw new Error('Expected a complete quick comparison trace with the reviewed model')
}
// No free-form keys, report content, identifiers, wall times or search strings.
metrics.stage_duration_ms = {}
process.stdout.write(JSON.stringify({ metrics, evaluation }, null, 2) + '\n')
