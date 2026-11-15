import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { TestConsole } from '../assistants/TestConsole'
import type { Assistant } from '../assistants/types'
import type { TenantMembership } from '../../types'

type TrialChannel = { id: string; name: string; type_name: string; assistant_id: string | null; assistant_name: string | null; environment: string }

/** The “体验” action: talk to the channel's agent right here, as a person using the channel would. The channel's own look (welcome text,
 * quick questions) is edited under “设置”; the published page is the final word on how it renders. */
export function ChannelTrialDialog({ channel, tenant, onClose }: { channel: TrialChannel; tenant: TenantMembership; onClose: () => void }) {
  const { t } = useTranslation('channels')
  const [assistant, setAssistant] = useState<Assistant | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    apiRequest<Assistant>(`/api/v1/assistants/${channel.assistant_id}`, {}, tenant.id)
      .then((result) => { if (active) setAssistant(result) })
      .catch((requestError: Error) => { if (active) setError(requestError.message || t('trial.loadFailed')) })
    return () => { active = false }
  }, [channel.assistant_id, tenant.id, t])

  return (
    <div className="modal-backdrop confirm-backdrop" onClick={onClose} role="presentation">
      <div aria-labelledby="trial-title" aria-modal="true" className="create-modal channel-trial" onClick={(event) => event.stopPropagation()} role="dialog">
        <header className="channel-trial-head">
          <div><h2 id="trial-title">{t('trial.title', { name: channel.name })}</h2><small>{channel.type_name} · {channel.assistant_name} · {t(`environments.${channel.environment}`)}</small></div>
          <button aria-label={t('cancel')} className="icon-button" onClick={onClose} type="button"><X size={16} /></button>
        </header>
        <p className="wizard-muted">{t('trial.note')}</p>
        {error && <p className="form-error" role="alert">{error}</p>}
        {!assistant && !error && <p className="wizard-muted">…</p>}
        {assistant && <TestConsole assistant={assistant} tenant={tenant} />}
      </div>
    </div>
  )
}
