/**
 * History sidebar component with branding, model selector, and theme toggle.
 */

'use client'

import { useEffect, useRef } from 'react'
import Icon from './Icon'
import { Brand } from './Report'
import Image from 'next/image'
import Link from 'next/link'
import type { ResearchArchiveEntry, ResearchMode } from '@/lib/types'
import { MODEL_DISPLAY_NAMES } from '@/lib/types'
import { MODEL_OPTIONS } from '@/lib/model-catalog'

const RESEARCH_MODE_OPTIONS: { key: ResearchMode; name: string; desc: string }[] = [
  { key: 'quick', name: 'Schnell', desc: 'Kompakte Evidenzprüfung' },
  { key: 'balanced', name: 'Ausgewogen', desc: 'Tiefe und Laufzeit im Gleichgewicht' },
  { key: 'thorough', name: 'Gründlich', desc: 'Mehr Gegenbelege und Suchwege' },
]

interface ResearchLibraryProps {
  busy: boolean
  isOpen: boolean
  compact: boolean
  entries: ResearchArchiveEntry[]
  activeEntryId: string | null
  onSelectEntry: (entry: ResearchArchiveEntry) => void
  onRestore?: () => void
  onHideEntry: (id: string) => void
  onNewResearch: () => void
  onClose: () => void
  mounted: boolean
  theme: string | undefined
  onToggleTheme: () => void
  selectedModel: string
  onSelectModel: (model: string) => void
  selectedMode: ResearchMode
  onSelectMode: (mode: ResearchMode) => void
  backendConnected: boolean | null
  onCompare: () => void
  canCompare: boolean
}

function formatDate(iso: string): string {
  try {
    const d = new Date(iso)
    const now = new Date()
    const diff = now.getTime() - d.getTime()
    const mins = Math.floor(diff / 60000)
    if (mins < 1) return 'Gerade eben'
    if (mins < 60) return `vor ${mins} Min.`
    const hours = Math.floor(mins / 60)
    if (hours < 24) return `vor ${hours} Std.`
    const days = Math.floor(hours / 24)
    if (days < 7) return `vor ${days} Tag${days > 1 ? 'en' : ''}`
    return d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: '2-digit' })
  } catch {
    return ''
  }
}

function truncateQuery(query: string, max = 50): string {
  if (query.length <= max) return query
  return query.substring(0, max) + '...'
}

export default function ResearchLibrary({
  busy,
  isOpen,
  compact,
  entries,
  activeEntryId,
  onSelectEntry,
  onHideEntry,
  onRestore,
  onNewResearch,
  onClose,
  mounted,
  theme,
  onToggleTheme,
  selectedModel,
  onSelectModel,
  selectedMode,
  onSelectMode,
  backendConnected,
  onCompare,
  canCompare,
}: ResearchLibraryProps) {
  const modelDialog = useRef<HTMLDialogElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const currentModel = MODEL_OPTIONS.find((m) => m.key === selectedModel) ?? MODEL_OPTIONS[0]

  useEffect(() => {
    if (compact && isOpen) closeButton.current?.focus()
  }, [compact, isOpen])

  return (
    <>
      {isOpen && compact && (
        <button type="button" aria-hidden="true" tabIndex={-1} className="sideShade" onClick={onClose} />
      )}
      <aside
        className="side no-print"
        data-open={isOpen || undefined}
        aria-label="DeepSearch-Verlauf und Einstellungen"
        aria-hidden={!isOpen}
        inert={!isOpen}
        onKeyDown={(event) => {
          if (compact && event.key === 'Escape' && !modelDialog.current?.open) onClose()
        }}
      >
        <div className="sideHead">
          <Brand />
          <button
            ref={closeButton}
            className="iconBtn"
            onClick={onClose}
            aria-label="Verlauf schließen"
            title="Verlauf schließen"
          >
            <Icon name={compact ? 'close' : 'prev'} />
          </button>
        </div>
        <div className="sideStart">
          <button className="btn primary" disabled={busy} onClick={onNewResearch}>
            <Icon name="plus" />
            Neue DeepSearch
          </button>
          <button type="button" className="btn" onClick={onCompare} disabled={!canCompare}>
            <Icon name="matrix" />
            Synthesen vergleichen
          </button>
        </div>

        <div className="sideList">
          <h2>Verlauf</h2>
          {entries.length === 0 ? (
            <p>Noch keine Läufe</p>
          ) : (
            <ol>
              {entries.map((entry) => (
                <li key={entry.id}>
                  <button
                    type="button"
                    aria-current={activeEntryId === entry.id ? 'page' : undefined}
                    disabled={busy}
                    onClick={() => onSelectEntry(entry)}
                  >
                    <span>{entry.query}</span>
                    <small>
                      {formatDate(entry.createdAt)}, {MODEL_DISPLAY_NAMES[entry.model] || entry.model}
                    </small>
                  </button>
                  <button
                    className="iconBtn"
                    onClick={() => onHideEntry(entry.id)}
                    aria-label={`DeepSearch „${truncateQuery(entry.query)}“ auf diesem Gerät ausblenden`}
                    title="Auf diesem Gerät ausblenden"
                  >
                    <Icon name="hide" />
                  </button>
                </li>
              ))}
            </ol>
          )}
          {onRestore && (
            <button onClick={onRestore} className="textLink">
              Ausgeblendete wieder anzeigen
            </button>
          )}
        </div>

        <div className="sideSettings">
          <h2>Umfang</h2>
          <div className="seg small" role="group" aria-label="Umfang">
            {RESEARCH_MODE_OPTIONS.map((mode) => (
              <button
                key={mode.key}
                type="button"
                disabled={busy}
                onClick={() => onSelectMode(mode.key)}
                title={mode.desc}
                aria-pressed={selectedMode === mode.key}
              >
                {mode.name}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn modelTrigger"
            aria-haspopup="dialog"
            disabled={busy}
            onClick={() => modelDialog.current?.showModal()}
          >
            <ModelIcon icon={currentModel.icon} />
            <span>
              <small>KI-Modell</small> {currentModel.name}
            </span>
            <Icon name="down" />
          </button>
          <dialog className="reportDialog modelPicker" aria-labelledby="model-title" ref={modelDialog}>
            <button
              type="button"
              className="iconBtn close"
              aria-label="Schließen"
              onClick={() => modelDialog.current?.close()}
            >
              <Icon name="close" />
            </button>
            <h2 id="model-title">KI-Modell wählen</h2>
            <p>
              Für Planung und Bericht. Suche und separate Quellenprüfung können auch bei einem kostenlosen
              Modell Kosten verursachen.
            </p>
            {MODEL_OPTIONS.map((m) => (
              <button
                type="button"
                key={m.key}
                className="option"
                aria-pressed={selectedModel === m.key}
                onClick={() => {
                  onSelectModel(m.key)
                  modelDialog.current?.close()
                }}
              >
                <ModelIcon icon={m.icon} />
                <span>
                  <b>{m.name}</b>
                  {m.desc}
                </span>
                {selectedModel === m.key && <Icon name="check" />}
              </button>
            ))}
          </dialog>
          <div className="sideFoot">
            <p role="status" data-state={backendConnected ? 'on' : backendConnected === false ? 'off' : undefined}>
              {backendConnected ? 'Bereit' : backendConnected === false ? 'Offline' : 'Prüfe …'}
            </p>
            <Link href="/">Zur Literatursuche</Link>
            {mounted && (
              <button
                className="iconBtn"
                onClick={onToggleTheme}
                aria-label={
                  theme === 'dark' ? 'Helles Farbschema aktivieren' : 'Dunkles Farbschema aktivieren'
                }
                title="Farbschema wechseln"
              >
                <Icon name="theme" />
              </button>
            )}
          </div>
        </div>
      </aside>
    </>
  )
}

function ModelIcon({ icon }: { icon: string | null }) {
  return icon ? <Image src={icon} width={21} height={21} alt="" /> : <Icon name="workspace" />
}
