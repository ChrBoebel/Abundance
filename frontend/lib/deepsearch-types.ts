import type { Paper } from './scholar'
import type { ReactNode } from 'react'

export type DeepStage = 'plan' | 'retrieve' | 'cite' | 'review'
export type DeepMode = 'catalog' | 'web'
export type DeepQuery = {
  method: 'semantic' | 'hybrid' | 'lexical' | 'sample'
  query: string
  found: number
  translated?: boolean
}
export type DeepTrail = { from: Paper; to: Paper } // from cites to, never implies factual agreement
export type DeepResult = {
  question: string
  size: number
  preview: boolean
  searches: DeepQuery[]
  candidates: number // distinct IDs actually seen before selecting works
  papers: Paper[] // up to 6 prioritized starting points
  links: DeepTrail[] // up to 4 real edges to trace
  summary: string // descriptive counts only, no assertions about findings
  limitations: string[]
  elapsedMs: number
}

export type DeepSearchViewProps = {
  mode: DeepMode
  onMode: (mode: DeepMode) => void
  question: string
  onQuestion: (value: string) => void
  samples: string[] // example questions, click to prefill
  onStart: () => void // catalog starts now, web opens editable draft in workspace if configured
  onCancel: () => void
  stage: DeepStage | null
  result: DeepResult | null
  error: string
  workspace: boolean // web & AI can open workspace only if true
  recording: ReactNode // button "Live-Test ansehen" with actual recorded run
  onOpen: (paper: Paper) => void
  onSave: (paper: Paper) => void
  isSaved: (paper: Paper) => boolean
  onExport: (format: 'md' | 'ris' | 'bib') => void
  notice: string
}
