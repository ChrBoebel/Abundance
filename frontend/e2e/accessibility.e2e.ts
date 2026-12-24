import { test, expect, type Page } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

async function audit(page: Page, view: string) {
  // Colours in the middle of a transition would distort the contrast check.
  await page.evaluate(async () => {
    await document.fonts.ready
    const ending = document
      .getAnimations()
      .filter((a) => a.effect?.getComputedTiming().endTime !== Infinity && a.playState === 'running')
    await Promise.allSettled(ending.map((a) => a.finished))
  })
  const report = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze()
  const issues = report.violations.map((v) => ({
    rule: v.id,
    help: v.helpUrl,
    targets: v.nodes.map((node) => node.target),
  }))
  expect.soft(issues, view).toEqual([])
  expect
    .soft(await page.evaluate(() => document.documentElement.scrollWidth), view)
    .toBeLessThanOrEqual(page.viewportSize()!.width)
}

test('check the public reading flow with automated WCAG rules', async ({ page }) => {
  test.setTimeout(80000)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Womit fängst du an?' })).toBeVisible()
  await audit(page, 'home')
  await page.getByRole('button', { name: 'Daten & Methodik', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Erscheinungszeitraum')).toBeVisible()
  await audit(page, 'catalog')
  await dialog.getByRole('button', { name: 'Suchvergleich' }).click()
  await expect(dialog.getByRole('listitem')).toHaveCount(5)
  await audit(page, 'comparison')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Deep Learning', exact: true }).click()
  await expect(page.locator('.sRow').first()).toBeVisible()
  await audit(page, 'results')
  await page.locator('.sRow h3 button').first().click()
  await expect(page.getByLabel('Publikation', { exact: true }).locator('.braid .work').first()).toBeVisible()
  await audit(page, 'graph')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Farbschema wechseln' }).click()
  await audit(page, 'dark')
  await page.goto('/analyse')
  await audit(page, 'report')
  await page.goto('/deepsearch')
  await expect(page.getByRole('textbox', { name: 'Forschungsfrage' })).toBeVisible()
  await audit(page, 'deep landing')
  await page.getByText('Frühere Läufe, nur mit Websuche', { exact: true }).click()
  await page.getByRole('button', { name: /^Live-Test ansehen/ }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await audit(page, 'recorded live run')
  await page.keyboard.press('Escape')
  await page.getByRole('contentinfo').getByRole('link', { name: 'Lesepfad', exact: true }).click()
  await expect(page).toHaveTitle('Lesepfad · Abundance')
  await expect(page.getByRole('button', { name: 'Lesepfad finden' })).toBeEnabled()
  await audit(page, 'free reading path')
  await page.getByRole('button', { name: 'Welche Grundlagen hat Deep Learning?' }).click()
  await page.getByRole('button', { name: 'Lesepfad finden' }).click()
  await expect(page.locator('.deepResult')).toBeVisible()
  await audit(page, 'deep reading list')
})

test('check the dark start page, library and recorded answers with automated WCAG rules', async ({ page }) => {
  test.setTimeout(60000)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Womit fängst du an?' })).toBeVisible()
  await page.getByRole('button', { name: 'Farbschema wechseln' }).click()
  await expect(page.locator('html')).toHaveClass(/dark/)
  await audit(page, 'dark home')
  await page.goto('/?view=library')
  await expect(page.getByRole('heading', { name: 'Hier beginnt dein Faden' })).toBeVisible()
  await audit(page, 'dark empty library')
  await page.goto('/?view=results&q=deep+learning')
  await page.locator('.sSave').first().click()
  await page.goto('/?view=library')
  // The choice survives a new visit.
  await expect(page.locator('html')).toHaveClass(/dark/)
  await expect(page.locator('.shelf li')).toHaveCount(1)
  await audit(page, 'dark library')
  await page.goto('/deepsearch')
  const answers = page.getByRole('region', { name: 'Antwort mit Belegen' })
  await expect(answers.getByRole('blockquote').first()).toBeVisible()
  await audit(page, 'dark recorded answer')
  await answers.getByRole('group').getByRole('button').last().click()
  await expect(answers.getByRole('heading', { name: 'Das Modell antwortet nicht' })).toBeVisible()
  await audit(page, 'dark unanswered question')
})
