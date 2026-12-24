import { useEffect, useRef, useState, type ReactNode } from 'react'
import { narrow, trace } from './geometry'

type Spot = { x: number; top: number; bottom: number }
type Course = { phone: boolean; width: number; start: number; runs: Spot[]; join: Spot; stops: number[] }

/**
 * Children mark their role with data-thread: `start` is the question, `run` a
 * search, `join` the merged candidates and `stop` a work on the reading path.
 */
export default function ReadingPath({ children }: { children: ReactNode }) {
  const host = useRef<HTMLDivElement>(null)
  const lead = useRef<SVGPathElement>(null)
  const drawn = useRef(false)
  const [course, setCourse] = useState<Course>()
  useEffect(() => {
    const node = host.current
    if (!node) return
    const measure = () => {
      const origin = node.getBoundingClientRect()
      const spots = (role: string): Spot[] =>
        [...node.querySelectorAll(`[data-thread=${role}]`)].map((el) => {
          const r = el.getBoundingClientRect()
          return { x: (r.left + r.right) / 2 - origin.left, top: r.top - origin.top, bottom: r.bottom - origin.top }
        })
      const [start] = spots('start')
      const [join] = spots('join')
      if (!start || !join) return
      setCourse({
        phone: matchMedia(narrow).matches,
        width: origin.width,
        start: start.bottom + 14,
        runs: spots('run'),
        join,
        stops: spots('stop').map((s) => s.top + 30),
      })
    }
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    if (!course || drawn.current || !lead.current) return
    drawn.current = true
    trace(lead.current, 1300, 0, 'ease-out')
  }, [course])

  let content: ReactNode = null
  if (course?.phone) {
    const marks = [...course.runs.map((r) => r.top + 22), ...course.stops]
    content = (
      <>
        <path
          ref={lead}
          className="thread"
          strokeWidth={2.6}
          d={`M14 ${course.start}V${course.stops.at(-1) ?? course.join.top}`}
        />
        {marks.map((y) => (
          <circle key={y} className="pathRing" cx={14} cy={y} r={6} />
        ))}
      </>
    )
  } else if (course) {
    const { start, runs, join, stops, width } = course
    const middle = width / 2
    let d = `M${middle} ${join.bottom}`
    let last = join.bottom
    stops.forEach((y, i) => {
      const side = i % 2 ? -34 : 34
      d += `C${middle + side} ${last + (y - last) * 0.35} ${middle + side} ${y - (y - last) * 0.35} ${middle} ${y}`
      last = y
    })
    content = (
      <>
        {runs.map((r, i) => (
          <path
            key={'run' + i}
            className="thread"
            strokeWidth={2.2}
            d={
              `M${middle} ${start}C${middle} ${start + 50} ${r.x} ${r.top - 60} ${r.x} ${r.top}` +
              `M${r.x} ${r.bottom}C${r.x} ${r.bottom + 44} ${middle} ${join.top - 52} ${middle} ${join.top}`
            }
          />
        ))}
        <circle className="pathStop" cx={middle} cy={start} r={6} />
        <path ref={lead} className="thread" strokeWidth={2.8} d={d} />
        {stops.map((y, i) => (
          <g key={y}>
            <path
              className="thread"
              strokeWidth={1.6}
              d={`M${middle} ${y}H${middle + (i % 2 ? 1 : -1) * width * 0.055}`}
            />
            <circle className="pathStop" cx={middle} cy={y} r={9} />
          </g>
        ))}
      </>
    )
  }
  return (
    <div className="flow" ref={host}>
      <svg aria-hidden="true">{content}</svg>
      {children}
    </div>
  )
}
