/**
 * History sidebar component with branding, model selector, and theme toggle.
 */

'use client'

import { useEffect, useRef } from 'react'
import {
  Plus,
  EyeOff,
  Clock,
  X,
  Sun,
  Moon,
  ChevronUp,
  PanelLeftClose,
  Check,
  Sparkles,
  GitCompareArrows,
} from 'lucide-react'
import { Brand } from './Report'
import Image from 'next/image'
import type { ResearchArchiveEntry, ResearchMode } from '@/lib/types'
import { MODEL_DISPLAY_NAMES } from '@/lib/types'
import { MODEL_OPTIONS } from '@/lib/model-catalog'

const RESEARCH_MODE_OPTIONS: { key: ResearchMode; name: string; desc: string }[] = [
  { key: 'quick', name: 'Schnell', desc: 'Kompakte Evidenzprüfung' },
  { key: 'balanced', name: 'Ausgewogen', desc: 'Tiefe und Laufzeit im Gleichgewicht' },
  { key: 'thorough', name: 'Gründlich', desc: 'Mehr Gegenbelege und Recherchepfade' },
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
      {/* Mobile backdrop */}
      {isOpen && (
        <button
          type="button"
          aria-hidden="true"
          tabIndex={-1}
          className="fixed inset-0 bg-black/50 z-30 lg:hidden"
          onClick={onClose}
        />
      )}

      {/* Sidebar */}
      <aside
        aria-label="Rechercheverlauf und Einstellungen"
        aria-hidden={!isOpen}
        inert={!isOpen}
        onKeyDown={(event) => {
          if (compact && event.key === 'Escape' && !modelDialog.current?.open) onClose()
        }}
        className={`
          fixed lg:relative z-40 top-0 left-0 h-full
          w-72 flex-shrink-0 flex flex-col
          border-r transition-transform duration-300 ease-in-out
          lg:transition-[margin] lg:duration-300
          ${isOpen ? 'translate-x-0 lg:ml-0' : '-translate-x-full lg:-ml-72'}
        `}
        style={{
          background: 'hsl(var(--card))',
          borderColor: 'hsl(var(--border))',
        }}
      >
        {/* Logo + Brand Header */}
        <div className="p-4 border-b" style={{ borderColor: 'hsl(var(--border))' }}>
          <div className="flex items-center justify-between">
            <Brand />
            <button
              ref={closeButton}
              onClick={onClose}
              aria-label="Verlauf schließen"
              className="p-1.5 rounded-md hover:bg-white/10 transition"
              title="Sidebar schließen"
            >
              <PanelLeftClose
                className="w-4 h-4 hidden lg:block"
                style={{ color: 'hsl(var(--foreground) / 0.5)' }}
              />
              <X className="w-4 h-4 lg:hidden" style={{ color: 'hsl(var(--foreground) / 0.5)' }} />
            </button>
          </div>
          <div className="mt-2">
            <span
              className="text-xs font-semibold tracking-wider"
              style={{ color: 'hsl(var(--foreground) / 0.65)' }}
            >
              VERLAUF
            </span>
          </div>
        </div>

        {/* New Research Button */}
        <div className="p-3">
          <button
            disabled={busy}
            onClick={onNewResearch}
            className="w-full flex items-center gap-2 px-3 py-2.5 rounded-lg border border-dashed transition-all hover:border-solid"
            style={{
              borderColor: 'hsl(var(--primary) / 0.5)',
              color: 'hsl(var(--primary))',
            }}
          >
            <Plus className="w-4 h-4" />
            <span className="text-sm font-medium">Neue Recherche</span>
          </button>
          <button
            type="button"
            onClick={onCompare}
            disabled={!canCompare}
            className="mt-2 flex w-full items-center gap-2 rounded-lg px-3 py-2.5 text-sm transition disabled:cursor-not-allowed disabled:opacity-40"
            style={{ background: 'hsl(var(--foreground) / 0.05)' }}
          >
            <GitCompareArrows className="h-4 w-4" /> Synthesen vergleichen
          </button>
        </div>

        {/* Entries List */}
        <div className="flex-1 overflow-y-auto px-2 pb-2">
          {entries.length === 0 ? (
            <div
              className="flex flex-col items-center justify-center h-48 gap-3"
              style={{ color: 'hsl(var(--foreground) / 0.62)' }}
            >
              <Clock className="w-8 h-8" />
              <span className="text-sm">Noch keine Recherchen</span>
            </div>
          ) : (
            <div className="space-y-1">
              {entries.map((entry) => (
                <div
                  key={entry.id}
                  className="group relative rounded-lg px-3 py-2.5 transition-all"
                  style={{
                    background: activeEntryId === entry.id ? 'hsl(var(--primary) / 0.12)' : 'transparent',
                    borderLeft:
                      activeEntryId === entry.id ? '3px solid hsl(var(--primary))' : '3px solid transparent',
                  }}
                  onMouseEnter={(e) => {
                    if (activeEntryId !== entry.id) {
                      ;(e.currentTarget as HTMLElement).style.background = 'hsl(var(--foreground) / 0.05)'
                    }
                  }}
                  onMouseLeave={(e) => {
                    if (activeEntryId !== entry.id) {
                      ;(e.currentTarget as HTMLElement).style.background = 'transparent'
                    }
                  }}
                >
                  <button
                    type="button"
                    className="block w-full text-left pr-6"
                    aria-current={activeEntryId === entry.id ? 'page' : undefined}
                    disabled={busy}
                    onClick={() => onSelectEntry(entry)}
                  >
                    <span
                      className="block text-sm font-medium truncate"
                      style={{ color: 'hsl(var(--foreground) / 0.9)' }}
                    >
                      {truncateQuery(entry.query)}
                    </span>
                    <span className="flex items-center gap-2 mt-1 whitespace-nowrap">
                      <span className="text-xs" style={{ color: 'hsl(var(--foreground) / 0.65)' }}>
                        {formatDate(entry.createdAt)}
                      </span>
                      <span
                        className="text-xs px-1.5 py-0.5 rounded truncate"
                        title={MODEL_DISPLAY_NAMES[entry.model] || entry.model}
                        style={{
                          background: 'hsl(var(--primary) / 0.1)',
                          color: 'var(--body)',
                        }}
                      >
                        {MODEL_DISPLAY_NAMES[entry.model] || entry.model}
                      </span>
                    </span>
                  </button>
                  <button
                    onClick={(e) => {
                      e.stopPropagation()
                      onHideEntry(entry.id)
                    }}
                    className="absolute right-1.5 top-1.5 flex h-8 w-8 items-center justify-center rounded-md opacity-60 lg:opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus:opacity-100 transition-opacity hover:bg-red-500/20"
                    aria-label={`Recherche „${truncateQuery(entry.query)}“ auf diesem Gerät ausblenden`}
                    style={{ color: 'hsl(var(--foreground) / 0.65)' }}
                    title="Auf diesem Gerät ausblenden"
                  >
                    <EyeOff className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        {onRestore && (
          <button onClick={onRestore} className="text-xs py-3 px-2 text-primary">
            Ausgeblendete wieder anzeigen
          </button>
        )}
        {/* Footer: Model Selector + Theme Toggle */}
        <div className="border-t p-3 space-y-3" style={{ borderColor: 'hsl(var(--border))' }}>
          <div>
            <div
              className="px-1 pb-2 text-xs font-semibold tracking-wider"
              style={{ color: 'hsl(var(--foreground) / 0.65)' }}
            >
              RECHERCHEMODUS
            </div>
            <div
              className="grid grid-cols-3 gap-1 rounded-xl p-1"
              style={{ background: 'hsl(var(--foreground) / 0.04)' }}
            >
              {RESEARCH_MODE_OPTIONS.map((mode) => (
                <button
                  key={mode.key}
                  type="button"
                  disabled={busy}
                  onClick={() => onSelectMode(mode.key)}
                  className="rounded-lg px-2 py-2 text-xs font-medium transition"
                  style={{
                    background: selectedMode === mode.key ? 'hsl(var(--primary) / 0.18)' : 'transparent',
                    color:
                      selectedMode === mode.key ? 'hsl(var(--primary))' : 'var(--quiet)',
                  }}
                  title={mode.desc}
                  aria-pressed={selectedMode === mode.key}
                >
                  {mode.name}
                </button>
              ))}
            </div>
          </div>

          <button
            type="button"
            className="modelTrigger"
            aria-haspopup="dialog"
            disabled={busy}
            onClick={() => modelDialog.current?.showModal()}
          >
            <ModelIcon icon={currentModel.icon} />
            <span>
              KI-Modell<strong>{currentModel.name}</strong>
            </span>
            <ChevronUp size={16} />
          </button>
          <dialog className="reportDialog modelPicker" aria-labelledby="model-title" ref={modelDialog}>
            <button
              type="button"
              className="close"
              aria-label="Schließen"
              onClick={() => modelDialog.current?.close()}
            >
              <X size={20} />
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
                aria-pressed={selectedModel === m.key}
                onClick={() => {
                  onSelectModel(m.key)
                  modelDialog.current?.close()
                }}
              >
                <ModelIcon icon={m.icon} />
                <span>
                  <strong>{m.name}</strong>
                  {m.desc}
                </span>
                {selectedModel === m.key && <Check size={18} />}
              </button>
            ))}
          </dialog>
          {/* Bottom row: Theme toggle + Connection indicator */}
          <div className="flex items-center justify-between px-1">
            {mounted && (
              <button
                onClick={onToggleTheme}
                aria-label={
                  theme === 'dark' ? 'Helles Farbschema aktivieren' : 'Dunkles Farbschema aktivieren'
                }
                className="p-2 rounded-lg transition"
                style={{ color: 'hsl(var(--foreground) / 0.5)' }}
                onMouseEnter={(e) =>
                  ((e.currentTarget as HTMLElement).style.background = 'hsl(var(--foreground) / 0.07)')
                }
                onMouseLeave={(e) => ((e.currentTarget as HTMLElement).style.background = 'transparent')}
                title={theme === 'dark' ? 'Light Mode' : 'Dark Mode'}
              >
                {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
              </button>
            )}
            <div className="flex items-center gap-1.5" role="status" aria-live="polite">
              <div
                className={`w-2 h-2 rounded-full ${backendConnected ? 'bg-green-500' : backendConnected === false ? 'bg-amber-500' : 'bg-zinc-500'}`}
                title={backendConnected ? 'Backend verbunden' : 'Backend nicht erreichbar'}
              />
              <span className="text-xs" style={{ color: 'hsl(var(--foreground) / 0.65)' }}>
                {backendConnected ? 'Bereit' : backendConnected === false ? 'Offline' : 'Prüfe…'}
              </span>
            </div>
          </div>
        </div>
      </aside>
    </>
  )
}

function ModelIcon({ icon }: { icon: string | null }) {
  return icon ? <Image src={icon} width={21} height={21} alt="" /> : <Sparkles size={20} />
}
