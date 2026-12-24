'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import dynamic from 'next/dynamic'
import { exampleQuestions, readingMarkdown, readingPapers, researchCatalog } from '@/lib/lesepfad'
import type { ReadingResult, ReadingStage } from '@/lib/lesepfad-types'
import { bibliography, download, paperKey, type Paper } from '@/lib/scholar'
import { restoreLibrary } from '@/lib/scholar-library'
import PaperDialog from '@/components/scholar/PaperDialog'
import { pathHref, pathLimit } from '@/components/scholar/SiteHeader'
import PathView from './PathView'

const Reader = dynamic(() => import('@/components/scholar/Reader'), { ssr: false })

/**
 * The free search with several passes. Like every hit list it lives in the
 * address (?q=), so it can be shared, reloaded and left with the back button.
 */
export default function PathSearch({ workspace }: { workspace: boolean }) {
  const [question, setQuestion] = useState('')
  // The question field opens together with the question from the address, never before it.
  const [ready, setReady] = useState(false)
  const [stage, setStage] = useState<ReadingStage | null>(null)
  const [result, setResult] = useState<ReadingResult | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [trail, setTrail] = useState<Paper[]>([])
  const [reader, setReader] = useState(false)
  const [semantic, setSemantic] = useState(false)
  const [saved, setSaved] = useState<Paper[]>([])
  const current = useRef<AbortController | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const paper = trail.at(-1)

  const run = useCallback(async (text: string) => {
    const q = text.trim()
    current.current?.abort()
    current.current = null
    setStage(null)
    setError('')
    setResult(null)
    if (!q) return
    if (q.length < 3 || q.length > pathLimit) {
      setError(`Bitte verwende 3 bis ${pathLimit} Zeichen.`)
      return
    }
    const search = new AbortController()
    current.current = search
    try {
      const data = await researchCatalog(q, search.signal, setStage)
      if (!search.signal.aborted) setResult(data)
    } catch (cause) {
      if (!search.signal.aborted) {
        setError(
          cause instanceof Error && !(cause instanceof TypeError || cause instanceof DOMException)
            ? cause.message
            : 'Die Suche ist momentan nicht erreichbar. Bitte versuche es erneut.',
        )
      }
    } finally {
      if (current.current === search) {
        current.current = null
        setStage(null)
      }
    }
  }, [])

  useEffect(() => {
    function restore() {
      try {
        const { saved, damaged } = restoreLibrary(localStorage)
        setSaved(saved)
        if (damaged) setNotice('Einige lokale Einträge konnten nicht gelesen werden.')
      } catch {
        setNotice('Die Bibliothek ist nur in dieser Sitzung verfügbar.')
      }
    }
    function visit() {
      const q = new URLSearchParams(location.search).get('q') ?? ''
      setQuestion(q)
      setTrail([])
      void run(q)
    }
    let active = true
    // Not a frame callback: a slow or hidden page may paint seconds after it takes input.
    queueMicrotask(() => {
      if (!active) return
      restore()
      visit()
      setReady(true)
    })
    const catalog = new AbortController()
    fetch('/api/scholar?stats=1', { signal: catalog.signal })
      .then((r) => (r.ok ? r.json() : undefined))
      .then((stats) => setSemantic(Boolean(stats?.semanticAvailable)))
      .catch(() => undefined)
    window.addEventListener('storage', restore)
    window.addEventListener('popstate', visit)
    return () => {
      active = false
      catalog.abort()
      current.current?.abort()
      clearTimeout(timer.current)
      window.removeEventListener('storage', restore)
      window.removeEventListener('popstate', visit)
    }
  }, [run])
  function notify(message: string) {
    clearTimeout(timer.current)
    setNotice(message)
    timer.current = setTimeout(() => setNotice(''), 3500)
  }
  function isSaved(item: Paper) {
    return saved.some((p) => paperKey(p) === paperKey(item))
  }
  function toggle(item: Paper) {
    const remove = isSaved(item)
    const next = remove ? saved.filter((p) => paperKey(p) !== paperKey(item)) : [item, ...saved]
    setSaved(next)
    try {
      localStorage.setItem('abundance.library', JSON.stringify(next))
      notify(remove ? 'Aus der Bibliothek entfernt' : 'In der Bibliothek gespeichert')
    } catch {
      notify('Änderung nur für diese Sitzung gespeichert.')
    }
  }

  function start() {
    const href = pathHref(question)
    if (href !== location.pathname + location.search) history.pushState(null, '', href)
    void run(question)
  }

  function exportFile(format: 'md' | 'ris' | 'bib') {
    if (!result) return
    download(
      format === 'md' ? readingMarkdown(result) : bibliography(readingPapers(result), format),
      'abundance-lesepfad.' + format,
    )
  }
  function close() {
    setReader(false)
    setTrail([])
  }
  return (
    <>
      <PathView
        ready={ready}
        question={question}
        onQuestion={(value) => {
          setError('')
          setQuestion(value)
        }}
        samples={exampleQuestions}
        onStart={start}
        onCancel={() => {
          void run('')
          notify('Suche abgebrochen.')
        }}
        stage={stage}
        result={result}
        error={error}
        workspace={workspace}
        saved={saved.length}
        semantic={semantic}
        onOpen={(p) => setTrail([p])}
        isSaved={isSaved}
        onSave={toggle}
        onExport={exportFile}
        notice={notice}
      />
      {paper && (
        <div className="scholar" style={{ minHeight: 0 }}>
          {reader ? (
            <Reader title={paper.title} close={() => setReader(false)} />
          ) : (
            <PaperDialog
              key={paper.id}
              paper={paper}
              workspace={workspace}
              marked={isSaved(paper)}
              close={close}
              open={(p) => setTrail((old) => [...old.slice(-19), p])}
              bookmark={toggle}
              read={() => setReader(true)}
              cite={false}
              back={trail.length > 1 ? () => setTrail((old) => old.slice(0, -1)) : undefined}
            />
          )}
        </div>
      )}
    </>
  )
}
