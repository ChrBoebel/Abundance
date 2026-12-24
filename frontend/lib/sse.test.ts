import { describe, expect, it, vi } from 'vitest'

import { consumeServerSentStream, parseResearchEvent, parseServerSentFrame } from './sse'

describe('parseServerSentFrame', () => {
  it('parses identifiers and joins multi-line data', () => {
    expect(parseServerSentFrame('id: 42\ndata: first\ndata: second')).toEqual({
      id: '42',
      data: 'first\nsecond',
    })
  })

  it('ignores heartbeat comments and fields without data', () => {
    expect(parseServerSentFrame(': heartbeat')).toBeNull()
    expect(parseServerSentFrame('id: 12\nretry: 1000')).toBeNull()
  })
})

describe('consumeServerSentStream', () => {
  it('preserves frames split across transport chunks', async () => {
    const encoder = new TextEncoder()
    const chunks = [
      'id: 1\ndata: {"type":"run.',
      'accepted"}\n\n: heartbeat\n\nid: 2\ndata: done\n\n',
    ]
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
        controller.close()
      },
    })
    const onMessage = vi.fn()

    await consumeServerSentStream(stream, onMessage)

    expect(onMessage).toHaveBeenNthCalledWith(1, {
      id: '1',
      data: '{"type":"run.accepted"}',
    })
    expect(onMessage).toHaveBeenNthCalledWith(2, { id: '2', data: 'done' })
    expect(onMessage).toHaveBeenCalledTimes(2)
  })
})

describe('parseResearchEvent', () => {
  const parse = (value: unknown) => parseResearchEvent(JSON.stringify(value))

  it('accepts old and new stages and events', () => {
    for (const [type, stage] of [
      ['synthesis.started', 'synthesis'],
      ['evidence.search.completed', 'evidence'],
      ['review.completed', 'review'],
      ['claim.verification.started', 'verification'],
      ['report.writing.started', 'report'],
    ])
      expect(parse({ type, stage, data: { round: 2 } })).toEqual({ type, stage, data: { round: 2 } })
  })

  it('never presents a failed or unreadable gap review as a result', () => {
    const review = (data: object) => parse({ type: 'review.completed', data })?.data
    const follow_up_count = 0
    expect(review({ gap_count: 0, gap_review_failed: false, follow_up_count })).toEqual({
      gap_count: 0,
      gap_review_failed: false,
      follow_up_count,
    })
    for (const data of [{}, { gap_count: 0 }])
      expect(review({ ...data, gap_review_failed: true, follow_up_count })).toEqual({
        gap_review_failed: true,
        follow_up_count,
      })
    // Neither field means that no review ran.
    expect(review({ round: 2, follow_up_count })).toEqual({ round: 2, follow_up_count })
    for (const gap_count of [undefined, null, -1, 'PRIVATE'])
      expect(review({ round: 1, gap_count, gap_review_failed: false })).toEqual({ round: 1 })
    // Older servers do not send the field.
    expect(review({ round: 1, gap_count: 0 })).toEqual({ round: 1, gap_count: 0 })
    for (const gap_review_failed of [null, 0, 'PRIVATE'])
      expect(review({ round: 1, gap_count: 0, gap_review_failed })).toEqual({ round: 1 })
  })

  it('skips unknown events and keeps a known event with an unknown stage', () => {
    expect(parse({ type: 'future.event', stage: 'review' })).toBeNull()
    expect(parse({ type: 'constructor' })).toBeNull()
    expect(parse(null)).toBeNull()
    expect(parse(['run.completed'])).toBeNull()
    expect(parse({ type: 'run.completed', stage: 'future', data: { run_id: 'r' } })).toEqual({
      type: 'run.completed',
      data: { run_id: 'r' },
    })
  })
})
