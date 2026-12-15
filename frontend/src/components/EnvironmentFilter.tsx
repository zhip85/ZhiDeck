import { useTranslation } from 'react-i18next'
import type { TenantEnvironmentName } from '../types'

export function EnvironmentFilter({
  environments,
  value,
  onChange,
  disabled = false,
}: {
  environments: readonly TenantEnvironmentName[]
  value: TenantEnvironmentName
  onChange: (value: TenantEnvironmentName) => void
  disabled?: boolean
}) {
  const { t } = useTranslation('common')
  if (environments.length <= 1) {
    return <span className="environment-filter">{t('environment.label')}: {t(`environment.names.${value}`)}</span>
  }
  return (
    <label className="environment-filter">
      <span>{t('environment.label')}</span>
      <select disabled={disabled} onChange={(event) => onChange(event.target.value as TenantEnvironmentName)} value={value}>
        {environments.map((environment) => (
          <option key={environment} value={environment}>{t(`environment.names.${environment}`)}</option>
        ))}
      </select>
    </label>
  )
}
