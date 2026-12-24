import { verdictNames, verdictNote } from '../../lib/report'
import type { ClaimVerdict } from '@/lib/types'

export { verdictNames, verdictNote }

/** A knot on the thread: filled when the source holds, open when it does not. */
export default function Verdict({ verdict }: { verdict: ClaimVerdict }) {
  return (
    <span className="verdictMark" data-verdict={verdict}>
      <i aria-hidden="true" />
      {verdictNames[verdict]}
    </span>
  )
}
