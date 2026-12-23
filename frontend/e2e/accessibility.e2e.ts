import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

test('check the public reading flow with automated WCAG rules', async ({ page }) => {
  test.setTimeout(80000)
  const audit = async (view: string) => {
    await page.evaluate(() => document.fonts.ready)
    const report = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze()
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
  await page.goto('/')
  await expect(page.locator('.sRow').first()).toBeVisible()
  await audit('home')
  await page.getByRole('button', { name: 'Daten & Methodik', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Erscheinungszeitraum')).toBeVisible()
  await audit('catalog')
  await dialog.getByRole('button', { name: 'Suchvergleich' }).click()
  await expect(dialog.getByRole('listitem')).toHaveCount(5)
  await audit('comparison')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Deep Learning', exact: true }).click()
  await expect(page.locator('.sRow').first()).toBeVisible()
  await audit('results')
  await page.locator('.sRow h3 button').first().click()
  await expect(page.locator('.sPlot')).toBeVisible()
  await audit('graph')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Farbschema wechseln' }).click()
  await page.getByRole('button', { name: 'Entdecken', exact: true }).first().click()
  await expect(page.locator('.sRow').first()).toBeVisible()
  await audit('dark')
  await page.goto('/analyse')
  await audit('report')
})
