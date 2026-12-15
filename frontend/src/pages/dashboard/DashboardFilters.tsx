import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EnvironmentFilter } from '../../components/EnvironmentFilter'
import type { TenantEnvironmentName } from '../../types'
import type { DashboardAssistantOption, DashboardFilters as FilterOptions, RangePreset } from './types'

export function DashboardFiltersBar({
  filters,
  environment,
  environments,
  onEnvironment,
  preset,
  startDate,
  endDate,
  organizationId,
  assistantId,
  onPreset,
  onStartDate,
  onEndDate,
  onOrganization,
  onAssistant,
}: {
  filters: FilterOptions | null
  environment: TenantEnvironmentName
  environments: readonly TenantEnvironmentName[]
  onEnvironment: (value: TenantEnvironmentName) => void
  preset: RangePreset
  startDate: string
  endDate: string
  organizationId: string
  assistantId: string
  onPreset: (value: RangePreset) => void
  onStartDate: (value: string) => void
  onEndDate: (value: string) => void
  onOrganization: (value: string) => void
  onAssistant: (value: string) => void
}) {
  const { t } = useTranslation('dashboard')
  const [assistantSearch, setAssistantSearch] = useState('')
  const assistants = filters?.assistants.filter(
    (assistant: DashboardAssistantOption) =>
      (!organizationId || assistant.organization_ids.includes(organizationId))
      && assistant.name.toLocaleLowerCase().includes(assistantSearch.trim().toLocaleLowerCase()),
  ) ?? []

  return (
    <section className="dashboard-filters" aria-label={t('filters.label')}>
      <EnvironmentFilter environments={environments} onChange={onEnvironment} value={environment} />
      <label>
        <span>{t('filters.organization')}</span>
        <select onChange={(event) => onOrganization(event.target.value)} value={organizationId}>
          <option value="">{t('filters.allOrganizations')}</option>
          {filters?.organizations.map((organization) => (
            <option key={organization.id} value={organization.id}>
              {`${'　'.repeat(organization.depth)}${organization.name}`}
            </option>
          ))}
        </select>
      </label>
      <label className="dashboard-assistant-filter">
        <span>{t('filters.assistant')}</span>
        <input aria-label={t('filters.searchAssistant')} onChange={(event) => setAssistantSearch(event.target.value)} placeholder={t('filters.searchAssistant')} type="search" value={assistantSearch} />
        <select onChange={(event) => onAssistant(event.target.value)} value={assistantId}>
          <option value="">{t('filters.allAssistants')}</option>
          {assistants.map((assistant) => <option key={assistant.id} value={assistant.id}>{assistant.name}</option>)}
        </select>
      </label>
      <label>
        <span>{t('filters.period')}</span>
        <select onChange={(event) => onPreset(event.target.value as RangePreset)} value={preset}>
          <option value="today">{t('filters.today')}</option>
          <option value="7d">{t('filters.last7')}</option>
          <option value="30d">{t('filters.last30')}</option>
          <option value="90d">{t('filters.last90')}</option>
          <option value="custom">{t('filters.custom')}</option>
        </select>
      </label>
      {preset === 'custom' && (
        <div className="dashboard-date-range">
          <label><span>{t('filters.from')}</span><input aria-label={t('filters.from')} max={endDate} onChange={(event) => onStartDate(event.target.value)} type="date" value={startDate} /></label>
          <span aria-hidden="true">–</span>
          <label><span>{t('filters.to')}</span><input aria-label={t('filters.to')} min={startDate} onChange={(event) => onEndDate(event.target.value)} type="date" value={endDate} /></label>
        </div>
      )}
    </section>
  )
}
