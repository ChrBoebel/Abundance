/** Reviewed OpenRouter choices, matched to the backend ModelCatalog. */
export const DEFAULT_MODEL = 'deepseek-v4.1-flash-1214'

export const MODEL_OPTIONS = [
  { key: DEFAULT_MODEL, name: 'DeepSeek V4.1 Flash 1214', desc: 'Standard · Geringe Kosten', icon: '/model-icons/deepseek.svg' },
  { key: 'gemini-3.8-flash', name: 'Gemini 3.8 Flash', desc: 'Google · Mittlere Kosten', icon: '/model-icons/gemini-flash.svg' },
  { key: 'gpt-6.1-terra', name: 'GPT-6.1 Terra', desc: 'OpenAI · Mittlere Kosten', icon: null },
  { key: 'claude-sonnet-5.6', name: 'Claude Sonnet 5.6', desc: 'Anthropic · Hohe Kosten', icon: null },
  { key: 'glm-5.3-free', name: 'GLM 5.3 Free', desc: 'Z.ai · Kostenloses Modell mit Limits', icon: '/model-icons/glm.svg' },
  { key: 'deepseek-v4-flash', name: 'DeepSeek V4 Flash 0731', desc: 'DeepSeek · Geringe Kosten', icon: '/model-icons/deepseek.svg' },
  { key: 'gemini', name: 'Gemini 2.5 Flash Lite', desc: 'Google · Geringe Kosten', icon: '/model-icons/gemini.svg' },
  { key: 'deepseek', name: 'DeepSeek V3.2', desc: 'DeepSeek · Geringe Kosten', icon: '/model-icons/deepseek.svg' },
] as const

export type ModelAlias = typeof MODEL_OPTIONS[number]['key']

// Historical runs retain the exact names of retired models.
export const MODEL_DISPLAY_NAMES: Record<string, string> = {
  mercury: 'Mercury 2',
  glm: 'GLM-4.5-Air',
  'gemini-flash': 'Gemini 2.5 Flash',
  ...Object.fromEntries(MODEL_OPTIONS.map(({ key, name }) => [key, name])),
}

export function isModelAlias(value: unknown): value is ModelAlias {
  return MODEL_OPTIONS.some(({ key }) => key === value)
}

/** Migrate browser preferences only. Explicit API requests must use an active alias. */
export function restoreModelPreference(saved: string | null): ModelAlias {
  if (isModelAlias(saved)) return saved
  if (saved === 'glm') return 'glm-5.3-free'
  if (saved === 'gemini-flash') return 'gemini'
  return DEFAULT_MODEL
}
