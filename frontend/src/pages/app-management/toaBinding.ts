import { useEffect, useState } from 'react'
import { apiRequest, ApiRequestError } from '../../api'

export const TOA_MOUNT_API = '/api/v1/app-management/toa'

export type Binding = { institution_id: string | null; row_version: number }
type BindingState =
  | { status: 'unavailable' }
  | { status: 'ready'; binding: Binding }
  | { status: 'error'; message: string }
type LoadState = BindingState | { status: 'loading' }

export function useToABinding(tenantId: string | undefined, routeOpen: boolean, userId: string | undefined) {
  const [result, setResult] = useState<{
    tenantId: string
    userId: string
    attempt: number
    routeOpen: boolean
    state: BindingState
  }>()
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!tenantId || !userId) return
    const controller = new AbortController()
    const setState = (state: BindingState) => {
      if (!controller.signal.aborted) setResult({ tenantId, userId, attempt, routeOpen, state })
    }
    apiRequest<Binding>(TOA_MOUNT_API, { signal: controller.signal }, tenantId, true)
      .then((binding) => setState({ status: 'ready', binding }))
      .catch((error: Error) => setState(
        error instanceof ApiRequestError && [403, 404].includes(error.status)
          ? { status: 'unavailable' }
          : { status: 'error', message: error.message },
      ))
    return () => controller.abort()
  }, [tenantId, userId, attempt, routeOpen])

  // Keep the menu and page mounted while revalidating a confirmed binding.
  const visibleResult = result && result.tenantId === tenantId && result.userId === userId
    && (result.state.status === 'ready' || (result.attempt === attempt && result.routeOpen === routeOpen))
  const state: LoadState = !tenantId || !userId ? { status: 'unavailable' } :
    visibleResult ? result.state : { status: 'loading' }

  return {
    state,
    retry: () => setAttempt((value) => value + 1),
  }
}
