import { useTranslation } from 'react-i18next'
import { type Binding } from './toaBinding'
import { ToAMetricsOverview } from './ToAMetricsOverview'
import './app-management.css'

export function ToAApplicationPage({ tenantId, binding }: { tenantId: string; binding: Binding }) {
  const { t } = useTranslation('settings')

  return <div className="settings-page">
    <header className="page-heading">
      <h1>{t('toa.title')}</h1>
    </header>
    <section className="panel toa-panel">
      <h2>{t('toa.binding')}</h2>
      <p>{binding.institution_id
        ? t('toa.bound', { institution: binding.institution_id })
        : t('toa.unbound')}</p>
    </section>
    {binding.institution_id && <ToAMetricsOverview key={binding.row_version} tenantId={tenantId} />}
  </div>
}
