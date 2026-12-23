import { PublicReport } from '@/components/Report'
import { exampleFor, selection } from '@/lib/examples'
import { workspaceConfigured } from '@/lib/session'

type Props = { searchParams: Promise<{ thema?: string | string[] }> }

export async function generateMetadata({ searchParams }: Props) {
  const { report } = exampleFor((await searchParams).thema)
  return { title: report.title + ' · Abundance', description: report.summary.split('\n')[0] }
}

export default async function ExamplePage({ searchParams }: Props) {
  const { key, report, thesis } = exampleFor((await searchParams).thema)
  return (
    <PublicReport
      key={key}
      report={report}
      example={{ key, thesis, selection, workspace: workspaceConfigured() }}
    />
  )
}
