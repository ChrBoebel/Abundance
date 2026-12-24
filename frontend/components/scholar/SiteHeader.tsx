import { useTheme } from 'next-themes'
import Link from 'next/link'
import type { MouseEvent } from 'react'
import Icon from '../Icon'
import Mark from '../Mark'

export type Area = 'search' | 'deep' | 'library' | 'watch'
export type Place = Exclude<Area, 'deep'>

/**
 * The question travels in the fragment, so it is never sent to a server on the
 * way and nothing starts before the reader asks for it.
 */
export const deepHref = (question = '') => {
  const text = question.trim()
  return '/deepsearch' + (text ? '#' + encodeURIComponent(text) : '')
}

/** The free search with several passes runs from its address, like any hit list. */
export const pathLimit = 256
export const pathHref = (question = '') => {
  const q = question.trim()
  return '/lesepfad' + (q ? '?' + new URLSearchParams({ q }) : '')
}

type Props = {
  area?: Area
  workspace: boolean
  saved?: number
  question?: string
  busy?: boolean
  /** Switches views in place. Without it every area is an ordinary page visit. */
  go?: (area: Place) => void
}

export default function SiteHeader({ area, workspace, saved = 0, question, busy, go }: Props) {
  const { resolvedTheme, setTheme } = useTheme()
  const visit = (place: Place) => (e: MouseEvent) => {
    if (!go || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    go(place)
  }
  const here = (place: Area) => (area === place ? ('page' as const) : undefined)
  return (
    <header className="siteHeader no-print">
      <Link href="/" className="brand" onClick={visit('search')}>
        <Mark busy={busy} />
        Abundance
      </Link>
      <nav aria-label="Bereiche">
        <Link href="/" aria-current={here('search')} onClick={visit('search')}>
          <Icon name="search" />
          Suche
        </Link>
        <Link href={deepHref(question)} aria-current={here('deep')}>
          <Icon name="deep" />
          DeepSearch
        </Link>
        <Link href="/?view=library" aria-current={here('library')} onClick={visit('library')}>
          <Icon name="library" />
          Bibliothek
          {saved > 0 && <b>{saved}</b>}
        </Link>
        <Link href="/?view=alerts" aria-current={here('watch')} onClick={visit('watch')}>
          <Icon name="watch" />
          Suchaufträge
        </Link>
      </nav>
      <Link href={workspace ? '/workspace' : '/analyse'} prefetch={false} className="btn small siteDesk">
        <Icon name={workspace ? 'workspace' : 'report'} />
        {workspace ? 'Arbeitsbereich' : 'Beispielanalysen'}
      </Link>
      <button
        className="iconBtn"
        aria-label="Farbschema wechseln"
        title="Farbschema wechseln"
        onClick={() => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark')}
      >
        <Icon name="theme" />
      </button>
    </header>
  )
}
