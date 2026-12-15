import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate } from 'react-router-dom'
import PortalChat from '../../portal/PortalChat'
import { PortalCapabilityCardList } from './PortalCapabilityCards'
import type { CapabilityCard } from './PortalCapabilityCards'
import { ReadState } from './PortalReadState'
import { usePortalRead } from './usePortalRead'
import './mainConversation.css'

export default function PortalMainConversation({ conversationId, splitOpen, onCloseSplit }: {
  conversationId?: string; splitOpen: boolean; onCloseSplit: () => void
}) {
  const { t } = useTranslation('portalApp')
  const { state } = useLocation()
  const navigate = useNavigate()
  const initialError = conversationId && typeof state?.portalSendError === 'string' ? state.portalSendError : undefined
  const [revision, setRevision] = useState(0)
  const cards = usePortalRead<{ items: CapabilityCard[] }>(conversationId ? null : '/api/v1/portal/me/capability-cards', revision)

  return (
    <div className="portal-workspace">
      <PortalChat conversationId={conversationId} initialError={initialError} mainConversation onCloseSplit={splitOpen ? onCloseSplit : undefined}>
        <section className="panel portal-work-section" aria-labelledby="portal-capability-title">
          <h2 id="portal-capability-title">{t('main.capabilities')}</h2>
          <ReadState response={cards} retry={() => setRevision((value) => value + 1)}>
            {({ items }) => <PortalCapabilityCardList cards={items} onDispatch={() => navigate('/portal/dispatch')} />}
          </ReadState>
        </section>
      </PortalChat>
    </div>
  )
}
