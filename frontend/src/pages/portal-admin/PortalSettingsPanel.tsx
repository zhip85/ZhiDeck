import { useState } from 'react'
import { Palette, Sparkles } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { TenantMembership } from '../../types'
import { EnterprisePanel } from './EnterprisePanel'
import { SettingsPanel } from './SettingsPanel'

type Section = 'ai' | 'experience'
const SECTIONS: Section[] = ['ai', 'experience']

/** Portal configuration in one place: the default enterprise AI (publish-gated) and the employee experience
 * (save immediately). These stay as separate tabs because their save semantics differ. */
export function PortalSettingsPanel({ tenant }: { tenant: TenantMembership }) {
  const { t } = useTranslation('portal')
  const [section, setSection] = useState<Section>('ai')

  return (
    <div className="portal-settings-workspace portal-settings-host">
      <div className="portal-settings-sections" role="tablist" aria-label={t('settings.sectionsLabel')}>
        {SECTIONS.map((key, index) => {
          const Icon = key === 'ai' ? Sparkles : Palette
          return <button type="button" role="tab" id={`portal-settings-tab-${key}`} aria-controls={`portal-settings-panel-${key}`} aria-selected={section === key} tabIndex={section === key ? 0 : -1} key={key} onClick={() => setSection(key)} onKeyDown={event => { const next = event.key === 'ArrowRight' ? (index + 1) % SECTIONS.length : event.key === 'ArrowLeft' ? (index + SECTIONS.length - 1) % SECTIONS.length : event.key === 'Home' ? 0 : event.key === 'End' ? SECTIONS.length - 1 : -1; if (next >= 0) { event.preventDefault(); setSection(SECTIONS[next]); document.getElementById(`portal-settings-tab-${SECTIONS[next]}`)?.focus() } }}><Icon size={17} />{t(key === 'ai' ? 'builtin.title' : 'settings.experienceTitle')}</button>
        })}
      </div>
      <div id="portal-settings-panel-ai" role="tabpanel" aria-labelledby="portal-settings-tab-ai" hidden={section !== 'ai'} className="portal-settings-panel"><EnterprisePanel tenant={tenant} /></div>
      <div id="portal-settings-panel-experience" role="tabpanel" aria-labelledby="portal-settings-tab-experience" hidden={section !== 'experience'} className="portal-settings-panel"><SettingsPanel tenant={tenant} /></div>
    </div>
  )
}
