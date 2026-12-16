import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api'
import { usePortal } from '../../portal/portalContext'

export function usePortalRead<T>(path: string | null, revision: number) {
  const { request } = usePortal()
  const [response, setResponse] = useState<{ path: string; revision: number; data?: T; error?: string; status?: number }>()
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    request<T>(path, { signal: controller.signal })
      .then((data) => { if (!controller.signal.aborted) setResponse({ path, revision, data }) })
      .catch((error: Error) => { if (!controller.signal.aborted) setResponse({ path, revision, error: error.message, status: error instanceof ApiRequestError ? error.status : undefined }) })
    return () => controller.abort()
  }, [path, request, revision])
  return response?.path === path && response.revision === revision ? response : undefined
}
