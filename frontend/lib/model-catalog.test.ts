import { describe, expect, it } from 'vitest'
import {
  DEFAULT_MODEL,
  isModelAlias,
  MODEL_DISPLAY_NAMES,
  MODEL_OPTIONS,
  restoreModelPreference,
} from './model-catalog'

describe('research model catalog', () => {
  it('accepts each reviewed option exactly once and preserves active preferences', () => {
    const aliases = MODEL_OPTIONS.map(({ key }) => key)
    expect(aliases).toEqual([
      'deepseek-v4.1-flash-1214',
      'gemini-3.8-flash',
      'gpt-6.1-terra',
      'claude-sonnet-5.6',
      'glm-5.3-free',
      'deepseek-v4-flash',
      'gemini',
      'deepseek',
    ])
    expect(DEFAULT_MODEL).toBe(aliases[0])
    for (const { key, name } of MODEL_OPTIONS) {
      expect(isModelAlias(key)).toBe(true)
      expect(restoreModelPreference(key)).toBe(key)
      expect(MODEL_DISPLAY_NAMES[key]).toBe(name)
    }
  })

  it.each([
    ['mercury', 'Mercury 2', DEFAULT_MODEL],
    ['gemini-flash', 'Gemini 2.5 Flash', 'gemini'],
    ['glm', 'GLM-4.5-Air', 'glm-5.3-free'],
  ])('migrates %s for new research and keeps historical names', (old, name, current) => {
    expect(isModelAlias(old)).toBe(false)
    expect(MODEL_DISPLAY_NAMES[old]).toBe(name)
    expect(restoreModelPreference(old)).toBe(current)
  })

  it('rejects raw provider IDs, unknown keys and malformed options', () => {
    for (const value of [null, '', '__proto__', 'openai/gpt-6.1-terra']) {
      expect(isModelAlias(value)).toBe(false)
      expect(restoreModelPreference(value)).toBe(DEFAULT_MODEL)
    }
    expect(isModelAlias(['deepseek'])).toBe(false)
    expect(isModelAlias(1)).toBe(false)
  })
})
