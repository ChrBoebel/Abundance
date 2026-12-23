'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { Brand, PublicReport } from './Report'
import { publicReportFromUnknown } from '@/lib/research-records'
import type { PublicResearchReport } from '@/lib/types'

export default function SharedReportView({ token }: { token: string }) {
  const [report, setReport] = useState<PublicResearchReport | null>(null)
  const [status, setStatus] = useState('Lade geteilte Recherche…')

  useEffect(() => {
    const controller = new AbortController()
    const load = async () => {
      try {
        const response = await fetch(`/api/shared/${encodeURIComponent(token)}`, {
          cache: 'no-store',
          signal: controller.signal,
        })
        const payload = (await response.json()) as { report?: unknown }
        const parsed = publicReportFromUnknown(payload.report)
        if (!response.ok || !parsed) throw new Error('not found')
        setReport(parsed)
        setStatus('')
      } catch (error) {
        if (error instanceof Error && error.name === 'AbortError') return
        setStatus('Diese Freigabe ist ungültig, nicht mehr verfügbar oder der Dienst ist offline.')
      }
    }
    void load()
    return () => controller.abort()
  }, [token])

  if (report) return <PublicReport report={report} />
  return (
    <main className="m-auto p-8 max-w-lg">
      <Brand />
      <h1 className="workspaceTitle mt-10">Geteilte Analyse</h1>
      <p role="status">{status}</p>
      <Link className="reportPrimary mt-6" href="/">
        Literatursuche öffnen
      </Link>
    </main>
  )
}
