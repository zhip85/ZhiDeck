import { useEffect, useState } from 'react'
import { apiRequest, ApiRequestError } from '../../api'

export const TOA_MOUNT_API = '/api/v1/app-management/toa'

export type Binding = { institution_id: string | null; row_version: number }
type LoadState =
  | { status: 'loading' }
  | { status: 'unavailable' }
  | { status: 'ready'; binding: Binding }
  | { status: 'error'; message: string }

export function useToABinding(tenantId: string | undefined, routeOpen: boolean) {
  const [result, setResult] = useState<{ tenantId: string; state: LoadState }>()
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!tenantId) return
    const controller = new AbortController()
    const setState = (state: LoadState) => {
      if (!controller.signal.aborted) setResult({ tenantId, state })
    }
    setState({ status: 'loading' })
    apiRequest<Binding>(TOA_MOUNT_API, { signal: controller.signal }, tenantId, true)
      .then((binding) => setState({ status: 'ready', binding }))
      .catch((error: Error) => setState(
        error instanceof ApiRequestError && [403, 404].includes(error.status)
          ? { status: 'unavailable' }
          : { status: 'error', message: error.message },
      ))
    return () => controller.abort()
  }, [tenantId, attempt, routeOpen])

  const state: LoadState = !tenantId ? { status: 'unavailable' } :
    result?.tenantId === tenantId ? result.state : { status: 'loading' }

  return {
    state,
    retry: () => setAttempt((value) => value + 1),
    saved: (binding: Binding) => {
      if (tenantId) setResult((current) => current?.tenantId === tenantId
        ? { tenantId, state: { status: 'ready', binding } }
        : current)
    },
  }
}
