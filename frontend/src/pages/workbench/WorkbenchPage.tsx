import { useTranslation } from 'react-i18next'
import { DeviceLicensePanel } from './DeviceLicensePanel'
import { WorkbenchPolicyPanel } from './WorkbenchPolicyPanel'

export function WorkbenchPage({ tenantId, canViewLicense, canManagePolicy, editable }: {
  tenantId: string
  canViewLicense: boolean
  canManagePolicy: boolean
  editable: boolean
}) {
  const { t } = useTranslation('platform')
  return <section className="settings-page">
    <header className="page-heading"><div><h1>{t('workbench.title')}</h1><p>{t('workbench.intro')}</p></div></header>
    {canViewLicense && <DeviceLicensePanel tenantId={tenantId} />}
    {canManagePolicy && <WorkbenchPolicyPanel tenantId={tenantId} editable={editable} />}
  </section>
}
