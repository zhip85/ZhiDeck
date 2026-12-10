import { useTranslation } from 'react-i18next'

export type AuditMetadata = {
  id: string
  action: string
  category: string
  result: string
  created_at: string
  actor_user_id: string | null
}

export function AuditMetadataCells({ entry }: { entry: AuditMetadata }) {
  const { t } = useTranslation('platform')
  return <>
    <td>{t(`workbench.audit.actions.${entry.action.replaceAll('.', '_')}`, { defaultValue: entry.action })}</td>
    <td>
      {entry.actor_user_id
        ? <span title={entry.actor_user_id} aria-label={entry.actor_user_id}>{entry.actor_user_id.slice(0, 8)}…</span>
        : t('workbench.audit.system')}
    </td>
  </>
}
