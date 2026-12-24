import { useEffect, useRef, useState, type RefObject } from 'react'
import { narrow, outline, trace } from './geometry'

type Piece = { d: string; at: number; over?: boolean; thick?: boolean }
type Shape = {
  frame: string
  knots: [number, number][]
  pieces: Piece[]
  finds: [number, number][]
  captions: [number, number, string][]
}

const sources = ['Katalog', 'Textstellen', 'Web']

/** Three strands lie side by side in turn, as in a flat plait. */
function plait(x: number, width: number, y: number, lanes: number[]): Piece[] {
  const turns = 1.5
  const size = 24
  const strand = (k: number, t: number) => {
    const angle = 2 * Math.PI * (turns * t) + (k * 2 * Math.PI) / 3 + Math.PI / 2
    // The strands arrive from their lanes and leave as one cord.
    const rest = Math.min(1, (1 - t) / 0.22)
    const close = rest * rest * (3 - 2 * rest)
    return { y: y + size * Math.sin(angle) * close, depth: Math.sin(2 * angle) }
  }
  const steps = 90
  const pieces: (Piece & { depth: number })[] = []
  for (let k = 0; k < 3; k++) {
    let d = ''
    let sign = 0
    let first = 0
    for (let i = 0; i <= steps; i++) {
      const t = i / steps
      const p = strand(k, t)
      const point = `${(x + width * t).toFixed(1)} ${p.y.toFixed(1)}`
      if (sign && Math.sign(p.depth) !== sign && Math.abs(p.depth) > 0.02) {
        pieces.push({ d: d + 'L' + point, at: first, over: first < 0.8, depth: sign })
        d = ''
      }
      if (!d) {
        d = 'M' + point
        first = t
        sign = Math.sign(p.depth) || 1
      } else d += 'L' + point
    }
    pieces.push({ d, at: first, over: first < 0.8, depth: sign })
    const start = strand(k, 0).y
    pieces.push({
      d: `M${x - 74} ${lanes[k]}C${x - 30} ${lanes[k]} ${x - 34} ${start} ${x} ${start}`,
      at: -0.4,
      depth: -2,
    })
  }
  return pieces.sort((a, b) => a.depth - b.depth)
}

function shape(canvas: DOMRect, box: DOMRect): Shape {
  if (matchMedia(narrow).matches) return { frame: outline(box, canvas, 17), knots: [], pieces: [], finds: [], captions: [] }
  const right = box.right - canvas.left
  const y = (box.top + box.bottom) / 2 - canvas.top
  const room = canvas.width - right
  const at = (share: number) => right + room * share
  const fork = right + 34
  const lanes = [y - 104, y, y + 104]
  // The order in which the plait picks the strands up from top to bottom.
  const pieces: Piece[] = []
  const finds: Shape['finds'] = []
  const lane = at(0.17)
  const braid = at(0.4)
  const cord = at(0.63)
  for (const [k, end] of lanes.entries()) {
    pieces.push({ d: `M${fork} ${y}C${fork + 46} ${y} ${lane - 50} ${end} ${lane} ${end}H${braid - 73}`, at: -1 })
    for (const share of [[0.3, 0.75], [0.15, 0.55, 0.9], [0.45, 0.85]][k])
      finds.push([lane + (braid - 74 - lane) * share, end])
  }
  pieces.push(...plait(braid, cord - braid, y, [lanes[0], lanes[2], lanes[1]]))
  // Checking: the cord turns back on itself once before it goes on.
  const loop = at(0.745)
  const r = Math.min(42, room * 0.058)
  pieces.push({
    d: `M${cord - 2} ${y}H${loop}A${r} ${r} 0 1 0 ${loop - r} ${y - r}C${loop - r} ${y - r * 0.2} ${loop + 4} ${y} ${loop + r + 14} ${y}H${at(0.84)}`,
    at: 1,
    thick: true,
  })
  // Writing: the thread lays itself into lines of text.
  const from = at(0.84)
  const to = canvas.width - 26
  const indent = Math.min(26, (to - from) * 0.24)
  pieces.push({
    d:
      `M${from} ${y}V${y - 30}Q${from} ${y - 42} ${from + 12} ${y - 42}H${to - 14}a14 14 0 0 1 0 28H${from + indent}` +
      `a14 14 0 0 0 0 28H${to - 14}a14 14 0 0 1 0 28H${from + indent}`,
    at: 1.5,
    thick: true,
  })
  const under = y + 84
  return {
    frame: outline(box, canvas, 19, 34),
    knots: [
      [right - 1, y],
      [cord, y],
    ],
    pieces,
    finds,
    captions: [
      ...sources.map((name, k): [number, number, string] => [lane, lanes[k] - 17, name]),
      [(braid + cord) / 2, under, 'Verbinden'],
      [loop - r * 0.4, under, 'Gegenprüfen'],
      [(from + to) / 2, under, 'Bericht'],
    ],
  }
}

/** What DeepSearch does with a question, told by one drawing: three sources, one cord, one check, one report. */
export default function Cord({ box }: { box: RefObject<HTMLElement | null> }) {
  const svg = useRef<SVGSVGElement>(null)
  const drawn = useRef(false)
  const [cord, setCord] = useState<Shape>()
  useEffect(() => {
    const canvas = svg.current
    const field = box.current
    if (!canvas || !field) return
    const observer = new ResizeObserver(() =>
      setCord(shape(canvas.getBoundingClientRect(), field.getBoundingClientRect())),
    )
    observer.observe(canvas)
    observer.observe(field)
    return () => observer.disconnect()
  }, [box])
  useEffect(() => {
    if (!cord || drawn.current || !svg.current) return
    drawn.current = true
    for (const path of svg.current.querySelectorAll<SVGPathElement>('path[data-at]')) {
      const at = Number(path.dataset.at)
      trace(path, at < 0 ? 420 : at >= 1 ? 700 : 260, 700 + at * 620, 'linear')
    }
  }, [cord])
  return (
    <svg ref={svg} className="plan cord" aria-hidden="true">
      {cord && (
        <>
          <path className="thread" strokeWidth={2.8} d={cord.frame} />
          {cord.pieces.map(({ d, at, over, thick }) => (
            <g key={d}>
              {over && <path className="cordGap" d={d} />}
              <path className="thread" data-at={at} strokeWidth={thick ? 4.4 : over === undefined ? 2.4 : 3.4} d={d} />
            </g>
          ))}
          {cord.finds.map(([x, y]) => (
            <circle key={x + ' ' + y} cx={x} cy={y} r={6} />
          ))}
          {cord.knots.map(([x, y]) => (
            <circle key={x} cx={x} cy={y} r={7.5} />
          ))}
          {cord.captions.map(([x, y, text]) => (
            <text key={text} x={x} y={y} textAnchor={sources.includes(text) ? 'start' : 'middle'}>
              {text}
            </text>
          ))}
        </>
      )}
    </svg>
  )
}
