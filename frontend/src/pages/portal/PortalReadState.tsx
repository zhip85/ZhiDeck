import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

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
