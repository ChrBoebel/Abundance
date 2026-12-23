import { redirect } from 'next/navigation'
import Explorer from '@/components/scholar/Explorer'
import { workspaceConfigured } from '@/lib/session'
import './scholar.css'

type Params = Record<string, string | string[] | undefined>

export default async function Page({ searchParams }: { searchParams: Promise<Params> }) {
  const values = await searchParams
  const p = new URLSearchParams()
  for (const key of ['q', 'view', 'method', 'sort', 'offset', 'since', 'oa', 'field', 'thema']) {
    const value = values[key]
    if (value) p.set(key, (Array.isArray(value) ? value[0] : value).slice(0, 256))
  }
  if (p.get('thema')) redirect('/analyse?thema=' + encodeURIComponent(p.get('thema')!))
  return <Explorer workspace={workspaceConfigured()} initialSearch={p.toString()} />
}
