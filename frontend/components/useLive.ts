import { useSyncExternalStore } from 'react'

const never = () => () => {}

/**
 * False until React has taken over the page. Text typed before that would be reset and a click would be lost,
 * so question fields stay read-only and their buttons wait. Mark those with data-early to keep them from fading.
 */
export const useLive = () =>
  useSyncExternalStore(
    never,
    () => true,
    () => false,
  )
