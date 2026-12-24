import { excludedText, noticeCheckText, noticeDate, noticeSource, noticeText } from '@/lib/notices'
import type { ExcludedWork, NoticeCheck, PublicationNotice } from '@/lib/types'
import { foundBy } from './deepsearch/TrackLanes'
import Icon from './Icon'

/** Short sign for lists and for places inside a link or button. */
export function NoticeMark({ notice }: { notice?: PublicationNotice }) {
  if (!notice) return null
  return (
    <span className="notice" data-status={notice.status}>
      {notice.status === 'retracted' ? <Icon name="cut" /> : <i aria-hidden="true" />}
      {noticeText(notice)}
    </span>
  )
}

/** The sign with its origin, date and the notice itself. */
export function NoticeLine({ notice, box }: { notice?: PublicationNotice; box?: boolean }) {
  if (!notice) return null
  return (
    <p className={'noticeLine' + (box ? ' noticeBox' : '')} data-status={notice.status}>
      <NoticeMark notice={notice} />
      <small>
        {noticeSource(notice)}
        {notice.date && ', ' + noticeDate(notice.date)}
        {notice.url && (
          <>
            {' · '}
            <a href={notice.url} target="_blank" rel="noopener noreferrer nofollow">
              Mitteilung lesen
            </a>
          </>
        )}
      </small>
    </p>
  )
}

/** Says something only if the check is known to be missing. Older data stays silent. */
export function NoticeState({ check }: { check?: NoticeCheck }) {
  return check?.available === false ? <p className="noticeState">{noticeCheckText(check)}</p> : null
}

export function ExcludedList({ works }: { works: ExcludedWork[] }) {
  return (
    <ul className="excludedList">
      {works.map(({ title, url, origins, notice }, i) => (
        <li key={i}>
          {url ? (
            <a href={url} target="_blank" rel="noopener noreferrer nofollow">
              {title}
            </a>
          ) : (
            <span>{title}</span>
          )}
          {origins.length > 0 && <small>gefunden {foundBy(origins)}</small>}
          <NoticeLine notice={notice} />
        </li>
      ))}
    </ul>
  )
}

export default function Excluded({ works }: { works?: ExcludedWork[] }) {
  if (!works?.length) return null
  return (
    <details className="excluded">
      <summary>
        <Icon name="cut" />
        {excludedText(works.length)} <Icon name="down" />
      </summary>
      <ExcludedList works={works} />
    </details>
  )
}
