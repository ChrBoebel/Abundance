/**
 * Hold back every animation frame the page asks for. A busy device or a hidden tab can paint the first one long
 * after React has taken over, and nothing a visitor does until then may be lost. Call this before page.goto().
 * @param {import('@playwright/test').Page} page
 * @returns {Promise<() => Promise<void>>} paints the held frames and lets all later ones pass
 */
export async function holdFrames(page) {
  await page.addInitScript(() => {
    const { requestAnimationFrame: next, cancelAnimationFrame: cancel } = window
    const held = new Map()
    let id = 0
    window.requestAnimationFrame = (callback) => {
      held.set(--id, callback)
      return id
    }
    window.cancelAnimationFrame = (frame) => void (held.delete(frame) || cancel.call(window, frame))
    addEventListener('test:frames', () => {
      window.requestAnimationFrame = next
      for (const callback of held.values()) next.call(window, callback)
    })
  })
  return () =>
    page.evaluate(async () => {
      dispatchEvent(new Event('test:frames'))
      for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame)
    })
}

/**
 * Read the question field in the very moment it accepts input.
 * @param {import('@playwright/test').Page} page
 * @returns {Promise<string>}
 */
export async function firstEditable(page) {
  const found = await page.waitForFunction(
    () => {
      const field = document.querySelector('textarea')
      return field && !field.readOnly && { value: field.value }
    },
    undefined,
    { polling: 10 },
  )
  return (await found.jsonValue()).value
}
