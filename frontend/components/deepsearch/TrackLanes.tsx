import type { Origin, ReportTrack } from '@/lib/types'

export const originNames: Record<Origin, string> = {
  catalog: 'Katalog',
  passages: 'Textstellen',
  web: 'Web',
}
export const originKeys = Object.keys(originNames) as Origin[]

/** "Katalog und Web" */
export const originList = (origins: Origin[]) =>
  new Intl.ListFormat('de-DE').format(
    originKeys.filter((key) => origins.includes(key)).map((key) => originNames[key]),
  )

export const foundBy = (origins?: Origin[]) => (origins?.length ? 'über ' + originList(origins) : '')

export type Knot = { state: 'open' | 'found' | 'none' | 'failed'; round?: number }
export type Lane = { origin: Origin; text: string; knots: Knot[]; lost?: boolean }

const count = (n: number, one: string, many: string) =>
  n.toLocaleString('de-DE') + ' ' + (n === 1 ? one : many)

/** A chosen source only counts as read once its reading has finished. Older records do not tell. */
const readText = (chosen: number, read?: number) =>
  read === undefined ? chosen + ' ausgewählt' : (read < chosen ? `${read} von ${chosen}` : read) + ' gelesen'

export function trackText(track: ReportTrack) {
  if (track.status === 'unavailable') return 'Nicht erreichbar'
  if (track.status === 'empty') return count(track.query_count, 'Suche', 'Suchen') + ', kein Treffer'
  // Being cited does not confirm anything. Older records only know which sources were used.
  const { opened_count: chosen, read_count: read, used_count: used, cited_count: cited } = track
  const use = cited === undefined ? used + ' verwendet' : (cited || 'keine') + ' zitiert'
  return `${count(track.hit_count, 'Treffer', 'Treffer')}, ${readText(chosen, read)}, ${use}`
}

/** A finished report only counts the searches, so every knot of a track looks the same. */
export const lanesOf = (tracks: ReportTrack[]): Lane[] =>
  originKeys.flatMap((origin) => {
    const track = tracks.find((t) => t.origin === origin)
    if (!track) return []
    const lost = track.status === 'unavailable'
    const state = lost ? 'failed' : track.status === 'empty' ? 'none' : 'found'
    return [
      {
        origin,
        lost,
        text: trackText(track),
        knots: Array.from({ length: track.query_count }, () => ({ state })),
      },
    ]
  })

/** Every track is a strand with one knot per search. A track that was not reached does not join the cord. */
export default function TrackLanes({ lanes, label }: { lanes: Lane[]; label: string }) {
  const middle = (lanes.length * 100) / 2
  return (
    <div className="lanes">
      <ul aria-label={label}>
        {lanes.map(({ origin, text, knots, lost }) => (
          <li key={origin} data-lost={lost || undefined}>
            <span>
              <b>{originNames[origin]}</b>
              <small>{text}</small>
            </span>
            <span className="laneKnots" aria-hidden="true">
              {knots.slice(0, 16).map(({ state, round }, i) => (
                <i
                  key={i}
                  data-state={state}
                  data-round={round !== knots[i - 1]?.round && i > 0 ? round : undefined}
                />
              ))}
            </span>
          </li>
        ))}
      </ul>
      <svg viewBox={`0 0 60 ${lanes.length * 100}`} preserveAspectRatio="none" aria-hidden="true">
        {lanes.map(
          ({ origin, lost }, i) =>
            !lost && (
              <path
                key={origin}
                className="thread"
                d={`M0 ${i * 100 + 50}C34 ${i * 100 + 50} 24 ${middle} 60 ${middle}`}
              />
            ),
        )}
      </svg>
    </div>
  )
}
