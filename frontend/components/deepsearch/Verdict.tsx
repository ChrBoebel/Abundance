import { verdictNames, verdictNote } from '../../lib/report'
import type { ClaimVerdict, PublicClaim } from '@/lib/types'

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

/**
 * Stands wherever a claim is shown to be read or judged. It only says what the method can show.
 * Whether the test succeeded, and within which margin, is not known here.
 */
export function ClaimCaveat({ claim }: { claim: PublicClaim }) {
  return claim.caveat === 'equivalence_test' ? (
    <small className="claimCaveat">Ein Äquivalenztest zeigt nicht, dass eine Wirkung genau null ist.</small>
  ) : null
}
