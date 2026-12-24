import { useEffect, useRef } from 'react'
import { calm } from './geometry'

function skein() {
  let d = 'M4 96'
  for (let i = 0; i <= 220; i++) {
    const t = i / 220
    const angle = t * 2 * Math.PI * 6.2 + 2.6
    const swell = Math.sin(Math.PI * Math.min(1, t * 1.08)) ** 0.6
    const radius = 43 * swell * (0.72 + 0.28 * Math.sin(t * 31))
    d += `L${(24 + t * 78 + radius * Math.cos(angle)).toFixed(1)} ${(96 + radius * Math.sin(angle) * 0.98).toFixed(1)}`
  }
  return d + 'C130 70 136 54 154 54C180 54 176 138 204 138C230 138 228 54 254 54C278 54 280 96 304 96'
}

type Drawing = { bars?: string[]; lines?: string; rings?: [number, number][]; threads: string[]; knots: [number, number, number][] }
const scenes: Record<'links' | 'path' | 'shelf', Drawing> = {
  links: {
    bars: ['M128 34H270', 'M128 74H232', 'M128 114H286', 'M128 154H210'],
    lines: 'M100 34C62 34 62 74 100 74M100 114C62 114 62 154 100 154',
    rings: [[100, 74]],
    threads: ['M100 34C30 34 30 154 100 154', 'M100 34C46 34 46 114 100 114'],
    knots: [
      [100, 34, 9],
      [100, 114, 7],
      [100, 154, 7],
    ],
  },
  path: {
    threads: [skein()],
    knots: [
      [154, 54, 8],
      [204, 138, 8],
      [254, 54, 8],
    ],
  },
  shelf: {
    bars: ['M92 27H262M92 47H190', 'M92 75H288M92 95H206', 'M92 123H236M92 143H170'],
    threads: ['M56 4V34C56 58 40 58 40 82S56 106 56 130V178'],
    knots: [
      [56, 34, 9],
      [40, 82, 9],
      [56, 130, 9],
    ],
  },
}

/** Small moving pictures that show what a function does. They play once when seen and on hover. */
export default function Scene({ name }: { name: keyof typeof scenes }) {
  const svg = useRef<SVGSVGElement>(null)
  useEffect(() => {
    const canvas = svg.current
    if (!canvas || calm()) return
    let running: Animation[] = []
    function play() {
      if (!canvas || running.some((a) => a.playState === 'running')) return
      running = [...canvas.querySelectorAll<SVGPathElement>('.thread')].map((path, i) => {
        path.style.strokeDasharray = '1 1'
        const drawing = path.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], {
          duration: 1300,
          delay: i * 250,
          easing: 'cubic-bezier(.45,0,.2,1)',
          fill: 'backwards',
        })
        drawing.onfinish = drawing.oncancel = () => path.style.removeProperty('stroke-dasharray')
        return drawing
      })
      canvas.querySelectorAll('.knot').forEach((knot, i) =>
        knot.animate([{ scale: 0 }, { scale: 1.35 }, { scale: 1 }], {
          duration: 420,
          delay: 350 + i * 330,
          fill: 'backwards',
          easing: 'ease-out',
        }),
      )
    }
    const seen = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return
        seen.disconnect()
        play()
      },
      { threshold: 0.5 },
    )
    seen.observe(canvas)
    const host = canvas.closest('a')
    host?.addEventListener('pointerenter', play)
    return () => {
      seen.disconnect()
      host?.removeEventListener('pointerenter', play)
      running.forEach((a) => a.cancel())
    }
  }, [])
  const { bars = [], lines, rings = [], threads, knots } = scenes[name]
  return (
    <svg ref={svg} className="scene" viewBox="0 0 308 188" aria-hidden="true">
      {bars.map((d) => (
        <path key={d} className="sceneBar" d={d} />
      ))}
      {lines && <path className="sceneLine" d={lines} />}
      {rings.map(([x, y]) => (
        <circle key={x + '-' + y} className="sceneRing" cx={x} cy={y} r={6} />
      ))}
      {threads.map((d) => (
        <path key={d.slice(0, 40)} className="thread" pathLength={1} strokeWidth={3} d={d} />
      ))}
      {knots.map(([x, y, r]) => (
        <circle key={x + '-' + y} className="knot" cx={x} cy={y} r={r} />
      ))}
    </svg>
  )
}
