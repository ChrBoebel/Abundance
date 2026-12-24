import '../scholar.css'
import { workspaceConfigured } from '@/lib/session'
import DeepSearch from '@/components/deepsearch/DeepSearch'

export const metadata = {
  title: 'DeepSearch · Abundance',
  description:
    'Ein Rechercheauftrag für Katalog, Textstellen und Web zugleich. Der Bericht nennt Belege, Einwände und Lücken.',
}

export default function DeepSearchPage() {
  return <DeepSearch workspace={workspaceConfigured()} />
}
