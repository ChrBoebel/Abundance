import { useEffect, useState } from 'react'
import { fieldLabel, initial, paperKey, search, type Query, type Result } from '@/lib/scholar'
import { alertKey, type Alert } from '@/lib/scholar-library'
import Icon from '../Icon'
import Scene from '../thread/Scene'

export default function Alerts({
  alerts,
  update,
  open,
}: {
  alerts: Alert[]
  update: (a: Alert[]) => void
  open: (q: Query) => void
}) {
  const [checks, setChecks] = useState<Record<string, Result | null>>({})
  useEffect(() => {
    const controller = new AbortController()
    async function checkAll() {
      for (const a of alerts) {
        if (controller.signal.aborted || a.query.method === 'crossref') return
        const result = await search(a.query, 0, controller.signal).catch(() => null)
        if (!controller.signal.aborted)
          setChecks((prev) => ({ ...prev, [alertKey(a.query)]: result?.method === 'sample' ? null : result }))
      }
    }
    void checkAll()
    return () => controller.abort()
  }, [alerts])
  if (!alerts.length)
    return (
      <div className="blank">
        <Scene name="path" />
        <h1>Noch keine Suchaufträge</h1>
        <p>
          Lege in der Trefferliste einen Suchauftrag an. Beim nächsten Besuch siehst du hier, was neu dazugekommen
          ist.
        </p>
        <div className="actions">
          <button className="btn primary" onClick={() => open(initial)}>
            Neue Suche
            <Icon name="arrow" />
          </button>
        </div>
      </div>
    )
  return (
    <>
      <header className="pageHead">
        <h1>Suchaufträge</h1>
        <p>
          Beim Öffnen vergleichen wir die ersten zwölf Treffer mit dem letzten gespeicherten Stand. Änderungen
          hängen von Aktualisierungen des lokalen Index ab.
        </p>
      </header>
      {alerts.map((a) => {
        const key = alertKey(a.query)
        const current = checks[key]
        const added = current?.items.filter((w) => !a.ids.includes(paperKey(w))) || []
        return (
          <article className="sWatch" key={key} data-new={added.length > 0 || undefined}>
            <button className="work" onClick={() => open(a.query)}>
              <u>{a.query.q}</u>
              <small>
                {fieldLabel(a.query.field) || 'Alle Fachgebiete'}
                {a.query.since && ', ab ' + a.query.since}
                {a.query.oa && ', Open Access'}, Stand vom {new Date(a.date).toLocaleDateString('de-DE')}
              </small>
            </button>
            <p role="status">
              {current === undefined
                ? 'Wird geprüft …'
                : current === null
                  ? 'Index nicht verfügbar'
                  : added.length + ' neue Treffer auf Seite 1'}
            </p>
            <button
              className="iconBtn"
              aria-label="Suchauftrag löschen"
              onClick={() => update(alerts.filter((x) => x !== a))}
            >
              <Icon name="trash" />
            </button>
            {current && added.length > 0 && (
              <div>
                <ul>
                  {added.map((w) => (
                    <li key={w.id}>{w.title}</li>
                  ))}
                </ul>
                <button
                  className="btn small"
                  onClick={() =>
                    update(
                      alerts.map((x) =>
                        x === a
                          ? {
                              ...a,
                              ids: current.items.map(paperKey),
                              date: new Date().toISOString(),
                              size: current.size,
                            }
                          : x,
                      ),
                    )
                  }
                >
                  <Icon name="check" />
                  Als gelesen markieren
                </button>
              </div>
            )}
          </article>
        )
      })}
    </>
  )
}
