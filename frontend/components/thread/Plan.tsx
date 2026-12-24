import { useEffect, useRef, useState, type RefObject } from 'react'
import type { ReadingStage } from '@/lib/lesepfad-types'
import { narrow, outline, trace } from './geometry'

const order: ReadingStage[] = ['plan', 'retrieve', 'cite', 'review']

type Shape = { frame: string; knot?: [number, number]; parts: Record<ReadingStage, string[]>; stops: [number, number][]; captions: [number, number, string][] }

function shape(canvas: DOMRect, box: DOMRect): Shape {
  const parts: Shape['parts'] = { plan: [], retrieve: [], cite: [], review: [] }
  if (matchMedia(narrow).matches) return { frame: outline(box, canvas, 17), parts, stops: [], captions: [] }
  const right = box.right - canvas.left
  const y = (box.top + box.bottom) / 2 - canvas.top
  const width = canvas.width
  const fork = right + 46
  const join = fork + (width - fork) * 0.42
  for (const shift of [-176, -88, 0, 88, 176]) {
    const lane = y + shift
    parts.plan.push(`M${fork} ${y}C${fork + 60} ${y} ${fork + 30} ${lane} ${fork + 100} ${lane}`)
    parts.retrieve.push(`M${fork + 100} ${lane}H${join - 100}`)
    parts.cite.push(`M${join - 100} ${lane}C${join - 30} ${lane} ${join - 60} ${y} ${join} ${y}`)
  }
  const works = 6
  const from = join + 24
  const step = (width - from - 10) / works
  const stops: [number, number][] = []
  let path = `M${join} ${y}`
  let last = join
  for (let i = 0; i < works; i++) {
    const x = from + step * (i + 0.45)
    const stop = y + (i % 2 ? 46 : -46)
    path += `C${last + step * 0.5} ${i ? y + (i % 2 ? -46 : 46) : y} ${x - step * 0.5} ${stop} ${x} ${stop}`
    last = x
    stops.push([x, stop])
  }
  parts.review.push(path + `C${last + 40} ${y + 46} ${width - 30} ${y} ${width + 20} ${y}`)
  const under = y + 176 + 36
  return {
    frame: outline(box, canvas, 19, 46),
    knot: [right - 1, y],
    parts,
    stops,
    captions: [
      [(fork + join) / 2, under, 'Mehrere Suchwege'],
      [(from + width - 20) / 2, under, 'Ein Lesepfad'],
    ],
  }
}

/**
 * Shows how DeepSearch works before it starts and how far it is while it runs:
 * the same thread, coloured up to the step that is really being worked on.
 */
export default function Plan({ box, stage }: { box: RefObject<HTMLElement | null>; stage: ReadingStage | null }) {
  const svg = useRef<SVGSVGElement>(null)
  const drawn = useRef(false)
  const [plan, setPlan] = useState<Shape>()
  useEffect(() => {
    const canvas = svg.current
    const field = box.current
    if (!canvas || !field) return
    const observer = new ResizeObserver(() =>
      setPlan(shape(canvas.getBoundingClientRect(), field.getBoundingClientRect())),
    )
    observer.observe(canvas)
    observer.observe(field)
    return () => observer.disconnect()
  }, [box])
  useEffect(() => {
    if (!plan || drawn.current || !svg.current) return
    drawn.current = true
    const delays: Record<string, number> = { frame: 0, plan: 350, retrieve: 650, cite: 900, review: 1100 }
    for (const path of svg.current.querySelectorAll('path')) {
      const part = path.dataset.part ?? 'frame'
      trace(path, part === 'review' ? 800 : 400, delays[part])
    }
  }, [plan])
  const now = stage ? order.indexOf(stage) : order.length
  return (
    <svg ref={svg} className="plan" data-running={stage ? true : undefined} aria-hidden="true">
      {plan && (
        <>
          <path className="thread" strokeWidth={2.8} d={plan.frame} />
          {order.map((part, i) =>
            plan.parts[part].map((d) => (
              <path
                key={part + d}
                className="thread"
                data-part={part}
                data-state={i > now ? 'open' : i === now ? 'now' : undefined}
                strokeWidth={part === 'review' ? 2.6 : 2}
                pathLength={stage && i === now ? 1 : undefined}
                d={d}
              />
            )),
          )}
          {plan.stops.map(([x, y]) => (
            <circle key={x} cx={x} cy={y} r={9} data-state={now < order.length ? 'open' : undefined} />
          ))}
          {plan.knot && <circle cx={plan.knot[0]} cy={plan.knot[1]} r={7} />}
          {plan.captions.map(([x, y, text]) => (
            <text key={text} x={x} y={y} textAnchor="middle">
              {text}
            </text>
          ))}
        </>
      )}
    </svg>
  )
}
