import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { Monitor, Cloud, ListChecks } from 'lucide-react'

export type CapabilityCard =
  | { id: string; execution: 'cloud'; title: string; app_id: string }
  | { id: 'devauto'; execution: 'devauto' }
  | { id: string; execution: 'local'; action: 'file.read' }

export function PortalCapabilityCardList({ cards, onDispatch }: { cards: CapabilityCard[]; onDispatch: () => void }) {
  const { t } = useTranslation('portalApp')
  if (cards.length === 0) return <p role="status">{t('main.noCapabilities')}</p>
  return (
    <ol className="portal-capability-grid">
      {cards.map((card) => (
        <li data-card-id={card.id} key={card.id}>
          {card.execution === 'devauto' ? (
            <Link className="portal-capability-card" to="/portal/devauto">
              <ListChecks aria-hidden="true" size={18} />
              <strong>DevAuto</strong>
              <small>{t('devauto.card')}</small>
            </Link>
          ) : card.execution === 'local' ? (
            <button className="portal-capability-card" onClick={onDispatch} type="button">
              <Monitor aria-hidden="true" size={18} />
              <strong>{t('main.readFile')}</strong>
              <small>{t('main.local')}</small>
            </button>
          ) : (
            <Link className="portal-capability-card" to={`/portal?app=${encodeURIComponent(card.app_id)}`}>
              <Cloud aria-hidden="true" size={18} />
              <strong>{card.title}</strong>
              <small>{t('main.cloud')}</small>
            </Link>
          )}
        </li>
      ))}
    </ol>
  )
}
