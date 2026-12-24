/** Small standards-oriented SSE decoder for fetch response streams. */

import { excludedFromUnknown, noticeFromUnknown } from './notices'
import { RESEARCH_STAGES, type ResearchEvent, type ResearchEventData } from './types'

// Every event name is listed, so TypeScript reports a missing one.
const EVENT_TYPES: Record<ResearchEvent['type'], true> = {
  'run.accepted': true,
  'run.completed': true,
  'run.metrics': true,
  'run.failed': true,
  'inquiry.scoping': true,
  'plan.created': true,
  'evidence.collection.started': true,
  'evidence.search.started': true,
  'evidence.search.completed': true,
  'evidence.search.failed': true,
  'evidence.opening.completed': true,
  'evidence.discovered': true,
  'evidence.excluded': true,
  'evidence.review.started': true,
  'review.completed': true,
  'synthesis.started': true,
  'claim.verification.started': true,
  'claim.verification.completed': true,
  'report.writing.started': true,
  'report.completed': true,
}

/** Keep a gap count only if the review succeeded. Zero must not stand for an unknown result. */
function gapReview({ gap_count, gap_review_failed: failed, ...data }: ResearchEventData): ResearchEventData {
  if (failed === true) return { ...data, gap_review_failed: true }
  const counted = typeof gap_count === 'number' && Number.isSafeInteger(gap_count) && gap_count >= 0
  // Older servers send the count without an outcome.
  if (!counted || (failed !== undefined && failed !== false)) return data
  return { ...data, gap_count, ...(failed === false ? { gap_review_failed: false } : {}) }
}

/** Keep readable notices only. The finished report states whether the check was complete. */
function withNotices({ evidence, works, ...data }: ResearchEventData): ResearchEventData {
  const { notice: sent, ...source } = evidence ?? {}
  const notice = noticeFromUnknown(sent)
  return {
    ...data,
    ...(evidence ? { evidence: { ...source, ...(notice ? { notice } : {}) } as typeof evidence } : {}),
    ...(works === undefined ? {} : { works: excludedFromUnknown(works).works }),
  }
}

/** Return null for events of a newer server. An unknown stage keeps the current one visible. */
export function parseResearchEvent(data: string): ResearchEvent | null {
  const event: unknown = JSON.parse(data)
  if (typeof event !== 'object' || event === null || !('type' in event)) return null
  const { type, stage, ...rest } = event as ResearchEvent
  if (!Object.hasOwn(EVENT_TYPES, type)) return null
  if (type === 'review.completed' && rest.data) rest.data = gapReview(rest.data)
  if ((type === 'evidence.discovered' || type === 'evidence.excluded') && rest.data)
    rest.data = withNotices(rest.data)
  return { ...rest, type, ...(stage && RESEARCH_STAGES.includes(stage) ? { stage } : {}) }
}

export interface ServerSentMessage {
  id?: string
  data: string
}

export function parseServerSentFrame(frame: string): ServerSentMessage | null {
  let id: string | undefined
  const data: string[] = []

  for (const rawLine of frame.split(/\r?\n/)) {
    if (!rawLine || rawLine.startsWith(':')) continue
    const separator = rawLine.indexOf(':')
    const field = separator === -1 ? rawLine : rawLine.slice(0, separator)
    let value = separator === -1 ? '' : rawLine.slice(separator + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'id') id = value
    if (field === 'data') data.push(value)
  }

  return data.length > 0 ? { id, data: data.join('\n') } : null
}

export async function consumeServerSentStream(
  stream: ReadableStream<Uint8Array>,
  onMessage: (message: ServerSentMessage) => void,
): Promise<void> {
  const reader = stream.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop() ?? ''
      for (const frame of frames) {
        const message = parseServerSentFrame(frame)
        if (message) onMessage(message)
      }
      if (done) break
    }

    const finalMessage = parseServerSentFrame(buffer)
    if (finalMessage) onMessage(finalMessage)
  } finally {
    reader.releaseLock()
  }
}
