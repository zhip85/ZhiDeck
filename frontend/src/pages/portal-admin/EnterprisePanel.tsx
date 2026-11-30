import { useCallback, useState } from 'react'
import { Settings2, Sparkles } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { TenantMembership } from '../../types'
import { BuiltinAgentPanel } from './BuiltinAgentPanel'

/** The default enterprise AI is the behaviour layer; resources and app cards are curated in CatalogPanel. */
export function EnterprisePanel({ tenant }: { tenant: TenantMembership }) {
  const { t } = useTranslation('portal')
  const [aiSummary, setAiSummary] = useState<{ published: boolean; publishedAt: string | null } | null>(null)
  const acceptAiSummary = useCallback((value: { published: boolean; publishedAt: string | null }) => setAiSummary(value), [])

  return (
    <div className="portal-settings portal-settings-workspace">
      <div className="portal-settings-overview">
        <div className="portal-settings-overview-identity">
          <span className="ai-settings-icon"><Settings2 size={22} /></span>
          <div>
            <strong>{t('settings.brand.namePlaceholder', { tenant: tenant.name })}</strong>
            <span><i className={aiSummary?.published ? 'is-published' : ''} />{t('settings.aiStatus')} · {aiSummary ? t(aiSummary.published ? 'settings.published' : 'settings.initialConfig') : t('loading')}{aiSummary?.publishedAt && ` · ${new Date(aiSummary.publishedAt).toLocaleString()}`}</span>
          </div>
        </div>
      </div>
      <p className="portal-settings-section-note"><span><Sparkles size={14} />{t('settings.publishRequired')}</span>{t('settings.aiTabHint')}</p>
      <div className="portal-settings-panel"><BuiltinAgentPanel tenantId={tenant.id} onSummary={acceptAiSummary} /></div>
    </div>
  )
}
