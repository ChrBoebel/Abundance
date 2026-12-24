/** Main Abundance research workspace. */
'use client'

import { useState, useEffect, useRef, useCallback } from 'react'
import { useTheme } from 'next-themes'
import { LogOut, Menu, Plus, Square } from 'lucide-react'
import Link from 'next/link'
import ResearchMessage from '@/components/ResearchMessage'
import ResearchTrail, { type LiveRound, type LiveSearch } from '@/components/ResearchTrail'
import InquiryComposer from '@/components/InquiryComposer'
import ResearchLibrary from '@/components/ResearchLibrary'
import dynamic from 'next/dynamic'
import { getHistory, saveEntry, hiddenRunIds, storeHiddenRunIds } from '@/lib/history'
import {
  archiveEntryFromStoredRun,
  claimChecksFromUnknown,
  evaluationFromUnknown,
  isStoredRunList,
  mergeArchiveEntries,
  metricsFromUnknown,
  publicReportFromUnknown,
} from '@/lib/research-records'
import { DEFAULT_MODEL, restoreModelPreference } from '@/lib/model-catalog'
import { consumeServerSentStream, parseResearchEvent } from '@/lib/sse'
import type {
  ClaimCheck,
  ResearchArchiveEntry,
  ResearchEvent,
  ResearchMessageRecord,
  ResearchMode,
  ResearchStage,
  PublicResearchReport,
  ReportEvaluation,
  RunMetrics,
  Source,
  ExcludedWork,
} from '@/lib/types'

const ReportComparison = dynamic(() => import('@/components/ReportComparison'))

function requestError(response: Response) {
  switch (response.status) {
    case 401:
      return 'Die Sitzung ist abgelaufen. Bitte melde dich erneut an.'
    case 413:
      return 'Die Frage ist zu lang. Bitte kürze sie und versuche es erneut.'
    case 422:
      return 'Bitte prüfe die Frage und die Modellauswahl.'
    case 429: {
      const seconds = Number(response.headers.get('Retry-After'))
      return seconds > 0
        ? `Zu viele Anfragen. Bitte versuche es in ${seconds} Sekunden erneut.`
        : 'Zu viele Anfragen. Bitte warte einen Moment.'
    }
    case 503:
      return 'Der DeepSearch-Dienst ist noch nicht einsatzbereit.'
    default:
      return 'Der DeepSearch-Dienst ist momentan nicht erreichbar.'
  }
}

function retrievalNotice(
  health: { retrieval_mode?: unknown; corpus_kind?: unknown; rag_embeddings?: unknown } | null,
) {
  const corpus =
    health?.corpus_kind === 'sample'
      ? 'einer kuratierten Auswahl von Studiennotizen'
      : health?.corpus_kind === 'configured'
        ? 'einem eigenen Belegbestand'
        : ''
  let origin = ''
  if (health?.retrieval_mode === 'web') origin = 'Abundance sucht mit Tavily im Web.'
  if (health?.retrieval_mode === 'local' && corpus)
    origin = `Abundance sucht Belege lokal in ${corpus} (RAG). Die Websuche ist aus.`
  if (health?.retrieval_mode === 'hybrid' && corpus)
    origin = `Durchsucht den Katalog, Textstellen in ${corpus} und das Web über Tavily.`
  // This describes the setup. A finished run records which search was actually used.
  if (origin && health?.retrieval_mode !== 'web') {
    if (health?.rag_embeddings === 'openrouter')
      origin +=
        ' Suchfragen können für die Vektorsuche zusätzlich an OpenRouter gehen und kosten.'
    if (health?.rag_embeddings === 'local') origin += ' Fehlt der lokale Vektorindex, gilt die Wortsuche.'
  }
  return origin
    ? `${origin} Frage und Quellenauszüge gehen an kostenpflichtige KI-Modelle über OpenRouter.`
    : 'Ein DeepSearch-Lauf kann Kosten bei externen Diensten verursachen.'
}

export default function ResearchWorkspace() {
  const { theme, setTheme } = useTheme()
  const [mounted, setMounted] = useState(false)
  const [result, setResult] = useState<ResearchMessageRecord | null>(null)
  const [question, setQuestion] = useState('')
  const [error, setError] = useState('')
  const [hidden, setHidden] = useState<string[]>([])
  const [isStreaming, setIsStreaming] = useState(false)
  const [stage, setStage] = useState<ResearchStage | null>(null)
  const [searches, setSearches] = useState<LiveSearch[]>([])
  const [rounds, setRounds] = useState<LiveRound[]>([])
  const [sources, setSources] = useState<Source[]>([])
  const [excluded, setExcluded] = useState<ExcludedWork[]>([])
  const [sessionExpired, setSessionExpired] = useState(false)
  const [selectedModel, setSelectedModel] = useState<string>(DEFAULT_MODEL)
  const [selectedMode, setSelectedMode] = useState<ResearchMode>('balanced')
  const [backendConnected, setBackendConnected] = useState<boolean | null>(null)
  const [notice, setNotice] = useState(() => retrievalNotice(null))
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [compact, setCompact] = useState(false)
  const [historyEntries, setHistoryEntries] = useState<ResearchArchiveEntry[]>([])
  const entries = historyEntries.filter((entry) => !hidden.includes(entry.id))
  const [activeEntryId, setActiveEntryId] = useState<string | null>(null)
  const [comparisonOpen, setComparisonOpen] = useState(false)

  const scrollRef = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLButtonElement>(null)
  const abortControllerRef = useRef<AbortController | null>(null)
  const runSettledRef = useRef(false)
  const pendingInquiryRef = useRef('')
  const contentRef = useRef('')
  const activeRunIdRef = useRef<string | null>(null)
  const pendingReportRef = useRef<PublicResearchReport | null>(null)
  const pendingChecksRef = useRef<ClaimCheck[] | undefined>(undefined)
  const pendingEvaluationRef = useRef<ReportEvaluation | undefined>(undefined)
  const pendingMetricsRef = useRef<RunMetrics | undefined>(undefined)

  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 1024px)')
    const syncSidebar = () => {
      setCompact(!desktop.matches)
      setSidebarOpen(desktop.matches)
    }
    desktop.addEventListener('change', syncSidebar)
    let active = true
    queueMicrotask(() => {
      if (!active) return
      setMounted(true)
      syncSidebar()
      if (location.hash.length > 1) {
        try {
          setQuestion(decodeURIComponent(location.hash.slice(1)).slice(0, 8000))
        } catch {
          /* Ignore invalid bookmarks. */
        }
        history.replaceState(null, '', '/workspace')
      }
      setHidden(hiddenRunIds())
      try {
        setSelectedModel(restoreModelPreference(localStorage.getItem('selectedModel')))
        const mode = localStorage.getItem('selectedResearchMode')
        if (mode === 'quick' || mode === 'balanced' || mode === 'thorough') setSelectedMode(mode)
      } catch {
        // Session-only use is still possible when browser storage is disabled.
      }
      const localEntries = getHistory()
      setHistoryEntries(localEntries)
      void fetch('/api/research-runs', { cache: 'no-store' })
        .then(async (response) => {
          if (!response.ok) return
          const payload: unknown = await response.json()
          if (!isStoredRunList(payload)) return
          const remoteEntries = payload.items.flatMap((item) => {
            const parsed = archiveEntryFromStoredRun(item)
            return parsed ? [parsed] : []
          })
          setHistoryEntries((previous) => mergeArchiveEntries(previous, remoteEntries))
        })
        .catch(() => undefined)
    })
    return () => {
      desktop.removeEventListener('change', syncSidebar)
      active = false
    }
  }, [])

  useEffect(() => () => abortControllerRef.current?.abort(), [])

  useEffect(() => {
    let active = true
    const checkBackend = async () => {
      try {
        const response = await fetch('/api/health', { cache: 'no-store' })
        const health = await response.json()
        if (!active) return
        setBackendConnected(health.backend === 'healthy')
        setNotice(retrievalNotice(health))
      } catch {
        if (!active) return
        setBackendConnected(false)
        setNotice(retrievalNotice(null))
      }
    }
    void checkBackend()
    const interval = window.setInterval(checkBackend, 30000)
    return () => {
      active = false
      window.clearInterval(interval)
    }
  }, [])

  useEffect(() => {
    scrollRef.current?.scrollTo(0, 0)
  }, [activeEntryId, isStreaming, result?.runId])

  function savePreference(key: string, value: string) {
    try {
      localStorage.setItem(key, value)
    } catch {
      setError('Der Browser speichert diese Einstellung nur für die aktuelle Sitzung.')
    }
  }

  const updateHidden = (ids: string[]) => {
    if (storeHiddenRunIds(ids)) {
      setHidden(ids)
      return true
    }
    setError('Der Browser konnte die Verlaufseinstellung nicht speichern.')
    return false
  }

  const resetResearchState = () => {
    setStage(null)
    setSearches([])
    setRounds([])
    setSessionExpired(false)
    setSources([])
    setExcluded([])
    contentRef.current = ''
    setError('')
    setResult(null)
    activeRunIdRef.current = null
    pendingReportRef.current = null
    pendingChecksRef.current = undefined
    pendingEvaluationRef.current = undefined
    pendingMetricsRef.current = undefined
  }

  const closeSidebar = useCallback(() => {
    setSidebarOpen(false)
    window.requestAnimationFrame(() => menuRef.current?.focus())
  }, [])

  const handleSelectEntry = useCallback(
    (entry: ResearchArchiveEntry) => {
      if (isStreaming) return
      setActiveEntryId(entry.id)
      setQuestion(entry.query)
      setError('')
      setResult({
        role: 'agent',
        content: entry.report,
        runId: entry.runId,
        report: entry.structuredReport,
        claimChecks: entry.claimChecks,
        evaluation: entry.evaluation,
        metrics: entry.metrics,
      })
      if (compact) closeSidebar()
    },
    [isStreaming, compact, closeSidebar],
  )

  const handleNewResearch = useCallback(() => {
    if (isStreaming) return
    setActiveEntryId(null)
    setQuestion('')
    resetResearchState()
    if (compact) closeSidebar()
  }, [isStreaming, compact, closeSidebar])

  const handleResearchEvent = (data: ResearchEvent) => {
    if (data.type === 'run.accepted' && typeof data.data?.run_id === 'string') {
      activeRunIdRef.current = data.data.run_id
    }
    if (data.stage) setStage(data.stage)

    const { unit_id: id, query, relation, origin, round } = data.data ?? {}
    const note = (entry: Omit<LiveRound, 'round'>) =>
      setRounds((prev) => {
        const current = round ?? 1
        const known = prev.find((item) => item.round === current)
        const next = { ...known, ...entry, round: current }
        return known ? prev.map((item) => (item === known ? next : item)) : [...prev, next]
      })
    if (data.type === 'evidence.search.started' && typeof id === 'string' && typeof query === 'string') {
      setSearches((prev) => [
        ...prev,
        { id, query, origin, round, challenge: relation === 'challenges', state: 'open' },
      ])
    } else if (data.type === 'evidence.search.completed') {
      const { hit_count: hits, lead_count: leads } = data.data ?? {}
      setSearches((prev) => prev.map((item) => (item.id === id ? { ...item, state: 'done', hits, leads } : item)))
    } else if (data.type === 'evidence.opening.completed') {
      note({ leads: data.data?.lead_count, opened: data.data?.opened_count })
    } else if (data.type === 'review.completed') {
      const { gap_count: gaps, gap_review_failed: gapReviewFailed, follow_up_count: followUps } = data.data ?? {}
      note({ gaps, gapReviewFailed, followUps })
    } else if (data.type === 'evidence.search.failed') {
      setSearches((prev) => prev.map((item) => (item.id === id ? { ...item, state: 'failed' } : item)))
    } else if (data.type === 'evidence.discovered') {
      const evidence = data.data?.evidence
      if (evidence) {
        try {
          const url = new URL(evidence.url)
          if (!['http:', 'https:'].includes(url.protocol)) return
          const title = evidence.title.length > 80 ? `${evidence.title.substring(0, 80)}...` : evidence.title
          const source: Source = {
            id: evidence.id,
            title,
            url: url.toString(),
            relation: evidence.relation,
            source_kind: evidence.source_kind,
            is_primary: evidence.is_primary,
            published_at: evidence.published_at,
            origins: evidence.origins,
            notice: evidence.notice,
          }
          setSources((prev) => {
            if (prev.some((item) => item.url === source.url)) return prev
            const next = [...prev, source]
            return next
          })
        } catch {
          // The backend applies the same URL policy; ignore malformed transport data.
        }
      }
    } else if (data.type === 'evidence.excluded') {
      const works = data.data?.works ?? []
      const same = (a: ExcludedWork, b: ExcludedWork) => (a.url ?? a.title) === (b.url ?? b.title)
      setExcluded((prev) => [...prev, ...works.filter((work) => !prev.some((known) => same(known, work)))])
      // A page can reveal the retraction after the work was already listed as found.
      const gone = new Set(works.map((work) => work.evidence_id))
      setSources((prev) => prev.filter((source) => !gone.has(source.id)))
    } else if (data.type === 'report.completed' && data.data?.content) {
      const report = data.data.content
      const structuredReport = publicReportFromUnknown(data.data.report)
      const evaluation = evaluationFromUnknown(data.data.evaluation)
      const claimChecks = claimChecksFromUnknown(data.data.claim_checks, structuredReport, evaluation)
      pendingReportRef.current = structuredReport
      pendingChecksRef.current = claimChecks
      pendingEvaluationRef.current = evaluation
      contentRef.current = report
      setResult({
        role: 'agent',
        content: report,
        runId: activeRunIdRef.current || undefined,
        report: structuredReport || undefined,
        claimChecks,
        evaluation,
      })
    } else if (data.type === 'run.metrics') {
      const metrics = metricsFromUnknown(data.data?.metrics)
      pendingMetricsRef.current = metrics
      setResult((previous) => (previous ? { ...previous, metrics } : null))
    } else if (data.type === 'run.completed') {
      runSettledRef.current = true
      const runId = activeRunIdRef.current
      const structuredReport = pendingReportRef.current
      const agentMessage = structuredReport?.markdown || contentRef.current
      if (pendingInquiryRef.current && runId && agentMessage) {
        const entry: ResearchArchiveEntry = {
          id: runId,
          runId,
          query: pendingInquiryRef.current,
          report: agentMessage,
          sources: structuredReport?.evidence || [],
          model: selectedModel,
          createdAt: new Date().toISOString(),
          structuredReport: structuredReport || undefined,
          claimChecks: pendingChecksRef.current,
          evaluation: pendingEvaluationRef.current,
          metrics: pendingMetricsRef.current,
        }
        saveEntry(entry)
        setActiveEntryId(entry.id)
        setHistoryEntries((previous) => mergeArchiveEntries(previous, [entry]))
      }
    } else if (data.type === 'run.failed') {
      runSettledRef.current = true
      const error = data.message || 'Der Lauf konnte nicht abgeschlossen werden.'
      setError(error)
    }
  }

  const handleSendMessage = async (message: string) => {
    abortControllerRef.current?.abort()
    const controller = new AbortController()
    abortControllerRef.current = controller
    runSettledRef.current = false
    pendingInquiryRef.current = message
    setActiveEntryId(null)
    setQuestion(message)
    resetResearchState()
    setIsStreaming(true)

    try {
      const response = await fetch('/api/research-runs/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ inquiry: message, model: selectedModel, mode: selectedMode }),
        signal: controller.signal,
      })
      if (!response.ok || !response.body) {
        setSessionExpired(response.status === 401)
        throw new Error(requestError(response))
      }

      await consumeServerSentStream(response.body, (messageEvent) => {
        if (controller.signal.aborted) return
        try {
          const event = parseResearchEvent(messageEvent.data)
          if (event) handleResearchEvent(event)
        } catch {
          console.error('Invalid research event received')
        }
      })
      if (!runSettledRef.current) {
        throw new Error('Die Verbindung zum Lauf wurde unerwartet beendet.')
      }
    } catch (error) {
      if (controller.signal.aborted) {
        setError('Lauf abgebrochen.')
        return
      }
      if (!runSettledRef.current) {
        const message =
          error instanceof Error ? error.message : 'Der Lauf konnte nicht gestartet werden.'
        setError(message)
      }
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null
        setIsStreaming(false)
      }
    }
  }

  return (
    <div className="flex h-full overflow-hidden">
      <ResearchLibrary
        busy={isStreaming}
        isOpen={sidebarOpen}
        compact={compact}
        entries={entries}
        activeEntryId={activeEntryId}
        onSelectEntry={handleSelectEntry}
        onHideEntry={(id) => {
          if (updateHidden([...hidden, id]) && activeEntryId === id) handleNewResearch()
        }}
        onRestore={hidden.length ? () => updateHidden([]) : undefined}
        onNewResearch={handleNewResearch}
        onClose={closeSidebar}
        mounted={mounted}
        theme={theme}
        onToggleTheme={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
        selectedModel={selectedModel}
        onSelectModel={(model) => {
          setSelectedModel(model)
          savePreference('selectedModel', model)
        }}
        selectedMode={selectedMode}
        onSelectMode={(mode) => {
          setSelectedMode(mode)
          savePreference('selectedResearchMode', mode)
        }}
        backendConnected={backendConnected}
        onCompare={() => setComparisonOpen(true)}
        canCompare={entries.length >= 2}
      />

      {comparisonOpen && <ReportComparison entries={entries} onClose={() => setComparisonOpen(false)} />}

      <main className="workspace flex flex-col flex-1 min-w-0" inert={compact && sidebarOpen}>
        <div className="workspaceBar no-print">
          {!sidebarOpen && (
            <button ref={menuRef} aria-label="Verlauf öffnen" onClick={() => setSidebarOpen(true)}>
              <Menu size={19} />
            </button>
          )}
          <Link href="/analyse">Beispielanalyse</Link>
          <div className="flex-1" />
          {result && (
            <button onClick={handleNewResearch}>
              <Plus size={16} /> Neue DeepSearch
            </button>
          )}
          <button
            aria-label="Abmelden"
            title="Abmelden"
            onClick={async () => {
              try {
                const response = await fetch('/api/auth/logout', { method: 'POST' })
                if (!response.ok) throw new Error()
                window.location.replace('/')
              } catch {
                setError('Abmeldung fehlgeschlagen. Bitte erneut versuchen.')
              }
            }}
          >
            <LogOut size={17} />
          </button>
        </div>
        <div className="overflow-y-auto flex-1" ref={scrollRef}>
          <div className="workContent">
            {error && (
              <p role="status" className="mb-5 text-sm">
                {error}
                {sessionExpired && (
                  <Link href={'/login#' + encodeURIComponent(question)} className="ml-2 underline">
                    Zur Anmeldung
                  </Link>
                )}
              </p>
            )}
            {result ? (
              <ResearchMessage key={result.runId || activeEntryId} message={result} question={question} />
            ) : isStreaming ? (
              <>
                <h1 className="workspaceTitle">{question}</h1>
                <ResearchTrail stage={stage} searches={searches} rounds={rounds} sources={sources} excluded={excluded} />
                <button className="action-button" onClick={() => abortControllerRef.current?.abort()}>
                  <Square size={14} /> Lauf abbrechen
                </button>
              </>
            ) : (
              <div className="startResearch">
                <div className="kicker">
                  <span />
                  Neue DeepSearch
                </div>
                <h1 className="workspaceTitle">Was möchtest du prüfen?</h1>
                <p className="mb-5 text-sm">{notice}</p>
                <InquiryComposer
                  ready={mounted}
                  question={question}
                  onChange={setQuestion}
                  onSubmit={handleSendMessage}
                />
              </div>
            )}
          </div>
        </div>
      </main>
    </div>
  )
}
