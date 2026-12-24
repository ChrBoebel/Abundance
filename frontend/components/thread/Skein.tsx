import { useEffect, useRef } from 'react'
import { trace } from './geometry'

const path = (() => {
  let d = 'M-400 330H60'
  for (let i = 0; i <= 900; i++) {
    const t = i / 900
    const angle = 2 * Math.PI * (13.4 * t + 0.5) + Math.sin(t * 21) * 0.6
    const edge = Math.min(1, t / 0.12, (1 - t) / 0.12)
    const swell = edge * edge * (3 - 2 * edge)
    const radius = 215 * swell ** 2.2 * (0.66 + 0.24 * Math.sin(t * 41.1 + 1) + 0.16 * Math.sin(t * 17.3))
    const x = (t < 0.5 ? 60 : 560) * (1 - swell) + 300 * swell + radius * Math.cos(angle) * 1.05
    const y = 330 + radius * Math.sin(angle + 0.5 * Math.sin(t * 6.2))
    d += `L${x.toFixed(1)} ${y.toFixed(1)}`
  }
  return d + 'H600'
})()

/** The tangle of the start page as a still picture that runs towards the form beside it. */
export default function Skein() {
  const line = useRef<SVGPathElement>(null)
  useEffect(() => {
    if (line.current) trace(line.current, 2400, 0, 'cubic-bezier(.45,0,.2,1)')
  }, [])
  return (
    <svg className="skein" viewBox="0 0 640 660" aria-hidden="true">
      <path ref={line} className="thread" strokeWidth={3} d={path} />
      <circle className="knot" cx={600} cy={330} r={9} />
    </svg>
  )
}
