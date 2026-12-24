/** Shared drawing helpers. Every line in the product comes out of these few shapes. */
export const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches
export const narrow = '(max-width: 859px)'

type Box = Pick<DOMRect, 'left' | 'right' | 'top' | 'bottom'>

/** Outline of an input, starting and ending in the middle of its right edge. */
export function outline(box: Box, origin: Pick<DOMRect, 'left' | 'top'>, radius: number, out = 0) {
  const left = box.left - origin.left + 1
  const right = box.right - origin.left - 1
  const top = box.top - origin.top + 1
  const bottom = box.bottom - origin.top - 1
  const middle = (top + bottom) / 2
  const r = radius
  return (
    `M${right} ${middle}V${bottom - r}Q${right} ${bottom} ${right - r} ${bottom}H${left + r}` +
    `Q${left} ${bottom} ${left} ${bottom - r}V${top + r}Q${left} ${top} ${left + r} ${top}H${right - r}` +
    `Q${right} ${top} ${right} ${top + r}V${middle}` +
    (out ? `H${right + out}` : '')
  )
}

/** Lays a line from its first to its last stitch. */
export function trace(path: SVGPathElement, duration: number, delay = 0, easing = 'ease-in-out') {
  if (calm()) return undefined
  const length = path.getTotalLength()
  if (!length) return undefined
  path.style.strokeDasharray = String(length)
  const drawing = path.animate([{ strokeDashoffset: length }, { strokeDashoffset: 0 }], {
    duration,
    delay,
    easing,
    fill: 'backwards',
  })
  drawing.onfinish = drawing.oncancel = () => path.style.removeProperty('stroke-dasharray')
  return drawing
}
