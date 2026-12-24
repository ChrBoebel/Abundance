import type { Paper } from '@/lib/scholar'
import { Modal } from './Modal'
import PaperDetail from './PaperDetail'

interface Props {
  paper: Paper
  workspace: boolean
  cite: boolean
  marked: boolean
  close: () => void
  back?: () => void
  open: (w: Paper) => void
  bookmark: (w: Paper) => void
  read: () => void
}

/** The same detail view as beside the result list, for places without a list. */
export default function PaperDialog({ close, back, ...detail }: Props) {
  return (
    <Modal title="Publikation" close={close} back={back} wide>
      <PaperDetail {...detail} />
    </Modal>
  )
}
