'use client'

import { useEffect } from 'react'

const nudge: Record<string, string> = {
  arrow: '4px 0',
  next: '3px 0',
  prev: '-3px 0',
  back: '-4px 0',
  out: '2px -2px',
  down: '0 2px',
  up: '0 -3px',
  share: '0 -2px',
}

/** Draws a sign again from its first stitch. */
function play(svg: Element) {
  if (svg.getAnimations({ subtree: true }).some((a) => a.playState === 'running')) return
  const path = svg.querySelector('path')
  if (!path) return
  if (svg.matches('.logo, .icThread')) {
    path.style.strokeDasharray = '1 1'
    const drawing = path.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], {
      duration: svg.matches('.logo') ? 950 : 700,
      easing: 'cubic-bezier(.4,0,.2,1)',
      fill: 'backwards',
    })
    drawing.onfinish = drawing.oncancel = () => path.style.removeProperty('stroke-dasharray')
    return
  }
  const move = nudge[(svg as SVGElement).dataset.icon ?? '']
  if (move)
    svg.animate([{ translate: '0 0' }, { translate: move }, { translate: '0 0' }], {
      duration: 380,
      easing: 'ease-in-out',
    })
}

/** One listener keeps every sign inside a control alive, without wiring each button. */
export default function Lively() {
  useEffect(() => {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return
    let last: Element | null = null
    function point(e: Event) {
      const control = (e.target as Element).closest?.('a, button, label, summary, .select') ?? null
      if (control === last) return
      last = control
      control?.querySelectorAll('.ic, .logo:not([data-busy])').forEach(play)
    }
    function focus(e: FocusEvent) {
      if ((e.target as Element).matches(':focus-visible')) point(e)
    }
    const timers: ReturnType<typeof setTimeout>[] = []
    document
      .querySelectorAll('.siteHeader .logo, .siteHeader nav .ic')
      .forEach((svg, i) => timers.push(setTimeout(() => play(svg), 150 + i * 170)))
    document.addEventListener('pointerover', point)
    document.addEventListener('focusin', focus)
    return () => {
      timers.forEach(clearTimeout)
      document.removeEventListener('pointerover', point)
      document.removeEventListener('focusin', focus)
    }
  }, [])
  return null
}
