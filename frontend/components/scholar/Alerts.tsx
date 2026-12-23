import { useEffect, useState } from 'react'
import { ArrowUpRight, Trash2 } from 'lucide-react'
import { fieldLabel, initial, paperKey, search, type Query, type Result } from '@/lib/scholar'
import { alertKey, type Alert } from '@/lib/scholar-library'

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
  return (
    <>
      <h1>Suchaufträge</h1>
      <p className="sMuted">
        Beim Öffnen vergleichen wir die ersten zwölf Treffer mit dem letzten gespeicherten Stand. Änderungen
        hängen von Aktualisierungen des lokalen Index ab.
      </p>
      {!alerts.length && (
        <div className="sEmpty">
          Speichere eine Suche in der Ergebnisliste.<button onClick={() => open(initial)}>Neue Suche</button>
        </div>
      )}
      {alerts.map((a) => {
        const key = alertKey(a.query),
          current = checks[key]
        const added = current?.items.filter((w) => !a.ids.includes(paperKey(w))) || []
        return (
          <article className="sWatch" key={key}>
            <button onClick={() => open(a.query)}>
              {a.query.q}
              <ArrowUpRight size={18} />
            </button>
            <p>
              {fieldLabel(a.query.field) || 'Alle Fachgebiete'} · Vergleich mit{' '}
              {new Date(a.date).toLocaleDateString('de-DE')} ·{' '}
              {current === undefined
                ? 'Wird geprüft …'
                : current === null
                  ? 'Index nicht verfügbar'
                  : added.length + ' neue Treffer auf Seite 1'}
            </p>
            {added.map((w) => (
              <p key={w.id}>{w.title}</p>
            ))}
            {current && !!added.length && (
              <button
                className="sText"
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
                Als gelesen markieren
              </button>
            )}
            <button aria-label="Suchauftrag löschen" onClick={() => update(alerts.filter((x) => x !== a))}>
              <Trash2 size={17} />
            </button>
          </article>
        )
      })}
    </>
  )
}
