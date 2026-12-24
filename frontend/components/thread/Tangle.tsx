import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
import { calm, narrow, outline, trace } from './geometry'

const clamp = (x: number) => Math.max(0, Math.min(1, x))
const ease = (x: number) => x * x * x * (x * (6 * x - 15) + 10)
const stitches = 1700

/** The outline of the search field runs on into a tangle. `slack` 1 pulls it straight. */
function tangle(stage: DOMRect, box: DOMRect, floor: number, slack: number) {
  const phone = matchMedia(narrow).matches
  const { width, height } = stage
  const right = box.right - stage.left - 1
  const middle = (box.top + box.bottom) / 2 - stage.top
  const x = phone ? width * 0.5 : width * 0.775
  const y = phone ? (floor + height) / 2 + 4 : height * 0.47
  const size = phone
    ? Math.min(width * 0.3, Math.max(26, (height - floor) * 0.37))
    : Math.min(width * 0.195, height * 0.37)
  const points: string[] = []
  for (let i = 0; i <= stitches; i++) {
    const t = i / stitches
    const angle = 2 * Math.PI * (15.4 * t + (phone ? 0.96 : 0.4)) + Math.sin(t * 21) * 0.6
    const radius = size * (0.66 + 0.24 * Math.sin(t * 41.1 + 1) + 0.16 * Math.sin(t * 17.3))
    const px = x + radius * Math.cos(angle) * 1.12 + size * 0.2 * Math.sin(t * 9.1)
    const py = y + radius * Math.sin(angle + 0.5 * Math.sin(t * 6.2)) + size * 0.16 * Math.cos(t * 11.7)
    const held = ease(clamp(t / 0.11)) * ease(clamp((1 - t) / 0.09)) * (1 - slack)
    const lineX = phone ? width - 10 + (t > 0.9 ? (t - 0.9) * 400 : 0) : right + 20 + (width + 20 - right) * t
    const lineY = phone ? floor - 4 + (y - floor + 4) * clamp(t / 0.11) : middle
    points.push((lineX + (px - lineX) * held).toFixed(1) + ' ' + (lineY + (py - lineY) * held).toFixed(1))
  }
  const start = phone
    ? outline(box, stage, 17) +
      `C${width - 12} ${middle} ${width - 10} ${middle + 10} ${width - 10} ${middle + 34}V${floor - 4}L`
    : outline(box, stage, 19, 20) + 'L'
  return { d: start + points.join('L'), knot: [right, middle] as const }
}

type Props = {
  box: RefObject<HTMLElement | null>
  /** Last element of the form, the tangle keeps clear of it on phones. */
  floor: RefObject<HTMLElement | null>
  slack: number
}

export default function Tangle({ box, floor, slack }: Props) {
  const svg = useRef<SVGSVGElement>(null)
  const state = useRef({ slack: 0, goal: 0, frame: 0, drawn: false })

  function draw() {
    const canvas = svg.current
    if (!canvas || !box.current || !floor.current) return
    const stage = canvas.getBoundingClientRect()
    if (!stage.width) return
    const bottom = floor.current.getBoundingClientRect().bottom - stage.top
    const { d, knot } = tangle(stage, box.current.getBoundingClientRect(), bottom, state.current.slack)
    canvas.querySelector('path')?.setAttribute('d', d)
    const dot = canvas.querySelector('circle')
    dot?.setAttribute('cx', String(knot[0]))
    dot?.setAttribute('cy', String(knot[1]))
  }

  useLayoutEffect(() => {
    const canvas = svg.current
    if (!canvas || !box.current || !floor.current) return
    const current = state.current
    draw()
    const path = canvas.querySelector('path')
    if (path && !current.drawn) {
      current.drawn = true
      trace(path, 2600, 0, 'cubic-bezier(.45,0,.2,1)')
    }
    const observer = new ResizeObserver(draw)
    // The form also moves when a line above it grows.
    for (const node of [canvas, box.current, floor.current, floor.current.parentElement!]) observer.observe(node)
    return () => {
      observer.disconnect()
      cancelAnimationFrame(current.frame)
      current.frame = 0
    }
    // The drawing reads live geometry, so it only has to be connected once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const current = state.current
    current.goal = slack
    if (calm()) {
      current.slack = slack
      draw()
      return
    }
    function pull() {
      current.slack += (current.goal - current.slack) * 0.17
      const settled = Math.abs(current.goal - current.slack) < 0.002
      if (settled) current.slack = current.goal
      draw()
      current.frame = settled ? 0 : requestAnimationFrame(pull)
    }
    if (!current.frame && current.slack !== slack) current.frame = requestAnimationFrame(pull)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slack])

  return (
    <svg ref={svg} className="tangle" aria-hidden="true">
      <path className="thread" strokeWidth={2.8} />
      <circle r={7} fill="var(--thread)" />
    </svg>
  )
}
