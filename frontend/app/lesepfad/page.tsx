import '../scholar.css'
import { workspaceConfigured } from '@/lib/session'
import PathSearch from '@/components/path/PathSearch'

export const metadata = {
  title: 'Lesepfad · Abundance',
  description:
    'Kostenlos suchen: Mehrere Suchläufe und das Zitationsnetz ergeben eine kurze, geordnete Leseliste.',
}

export default function PathPage() {
  return <PathSearch workspace={workspaceConfigured()} />
}
