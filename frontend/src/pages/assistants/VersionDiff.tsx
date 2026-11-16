import { useTranslation } from 'react-i18next'

export type VersionChange = {
  section: string
  field: string
  from: unknown
  to: unknown
  lines?: string[]
}

const show = (value: unknown) => (typeof value === 'string' ? value : JSON.stringify(value) ?? '—')

/** Differences grouped by section; prompt changes show a line diff. */
export function ChangeList({ changes }: { changes: VersionChange[] }) {
  const { t } = useTranslation('versions')
  return (
    <ul className="version-changes">
      {changes.map((change) => (
        <li key={`${change.section}:${change.field}`}>
          <div className="version-change-head">
            <strong>{t(`compare.sections.${change.section}`, { defaultValue: change.section })}</strong>
            <code>{change.field}</code>
          </div>
          {change.lines && change.lines.length > 0
            ? <pre className="version-lines">{change.lines.join('\n')}</pre>
            : (
              <dl className="version-change-values">
                <dt>{t('compare.from_label')}</dt><dd className="diff-from">{show(change.from)}</dd>
                <dt>{t('compare.to_label')}</dt><dd className="diff-to">{show(change.to)}</dd>
              </dl>
            )}
        </li>
      ))}
    </ul>
  )
}
