import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { usePortal } from '../../portal/portalContext'

export function usePortalRead<T>(path: string | null, revision: number) {
  const { request } = usePortal()
  const [response, setResponse] = useState<{ path: string; revision: number; data?: T; error?: string }>()
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    request<T>(path, { signal: controller.signal })
      .then((data) => { if (!controller.signal.aborted) setResponse({ path, revision, data }) })
      .catch((error: Error) => { if (!controller.signal.aborted) setResponse({ path, revision, error: error.message }) })
    return () => controller.abort()
  }, [path, request, revision])
  return response?.path === path && response.revision === revision ? response : undefined
}

export function ReadState<T>({ response, retry, children }: {
  response?: { data?: T; error?: string }
  retry: () => void
  children: (data: T) => ReactNode
}) {
  const { t } = useTranslation('portalApp')
  if (response?.error) return <div role="alert"><p>{response.error}</p><button className="text-button" onClick={retry} type="button">{t('retry')}</button></div>
  if (response?.data === undefined) return <p role="status">{t('loading')}</p>
  return children(response.data)
}
