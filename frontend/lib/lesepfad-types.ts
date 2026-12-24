import type { Paper } from './scholar'
import type { NoticeCheck } from './types'

export type ReadingStage = 'plan' | 'retrieve' | 'cite' | 'review'
export type ReadingQuery = {
  method: 'semantic' | 'hybrid' | 'lexical' | 'sample'
  query: string
  found: number
  translated?: boolean
}
export type ReadingTrail = { from: Paper; to: Paper } // from cites to, never implies factual agreement
export type ReadingResult = {
  question: string
  size: number
  preview: boolean
  searches: ReadingQuery[]
  candidates: number // distinct IDs actually seen before selecting works
  papers: Paper[] // up to 6 prioritized starting points
  links: ReadingTrail[] // up to 4 real edges to trace
  summary: string // descriptive counts only, no assertions about findings
  limitations: string[]
  notices?: NoticeCheck // available only if every catalog answer was checked
  elapsedMs: number
}

export type PathViewProps = {
  question: string
  onQuestion: (value: string) => void
  samples: string[] // example questions, click to prefill
  onStart: () => void // free search in the local catalogue
  onCancel: () => void
  stage: ReadingStage | null
  result: ReadingResult | null
  error: string
  workspace: boolean
  saved: number
  semantic: boolean // the multilingual search is available
  onOpen: (paper: Paper) => void
  onSave: (paper: Paper) => void
  isSaved: (paper: Paper) => boolean
  onExport: (format: 'md' | 'ris' | 'bib') => void
  notice: string
}
