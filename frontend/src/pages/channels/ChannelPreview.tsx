import type { CSSProperties } from 'react'

/**
 * A static preview of how a channel looks to its users, drawn the way that channel really appears:
 * - a website channel is a floating chat window with a round launcher in the corner of a web page (bottom right or bottom left);
 * - an H5 channel is a phone screen, either the whole screen or a drawer pulled up from the bottom;
 * - other channels (WhatsApp, WeChat) keep the plain chat card until they have a runtime of their own.
 */
export type ChannelPreviewProps = {
  type: string
  title: string
  welcome: string
  userText: string
  /** The agent's reply, plain text. */
  replyText?: string
  /** A sample card, when cards are on. */
  cardText?: string
  /** Quick replies, when they are on. */
  quick?: string[]
  color: string
  radius?: number
  dark?: boolean
  /** ``bottom-right`` / ``bottom-left`` for a website, ``fullscreen`` / ``drawer`` for H5. */
  entry?: string
}

function Chat({ type, title, welcome, userText, replyText, cardText, quick, color, radius, dark }: ChannelPreviewProps) {
  return (
    <div className={`pv-chat${dark ? ' dark' : ''}`} style={radius === undefined ? undefined : { borderRadius: radius }}>
      <header style={{ background: color }}>{title}</header>
      <div className="pv-messages">
        <p className="bubble bot">{welcome}</p>
        <p className="bubble user" style={type === 'website' ? { background: color, color: '#fff' } : undefined}>{userText}</p>
        {replyText && <p className="bubble bot">{replyText}</p>}
        {cardText && <p className="bubble bot">{cardText}</p>}
        {quick && quick.length > 0 && <p className="pv-quick">{quick.map((text) => <span key={text}>{text}</span>)}</p>}
      </div>
    </div>
  )
}

/** A made-up company web page the chat window floats over: navigation, a hero with a picture, three feature cards. It is only
 * scenery, so it is drawn in grey bars with the channel's brand colour as its accent, so the whole picture reads as one site. */
export function SitePage({ accent, compact = false }: { accent: string; compact?: boolean }) {
  return (
    <div aria-hidden="true" className={`sp${compact ? ' compact' : ''}`} style={{ '--sp-accent': accent } as CSSProperties}>
      <div className="sp-nav"><span className="sp-logo" /><i /><i /><i /><i /><span className="sp-grow" /><span className="sp-btn" /></div>
      <div className="sp-hero">
        <div className="sp-hero-copy"><i className="sp-h" style={{ width: '82%' }} /><i className="sp-h" style={{ width: '58%' }} /><i className="sp-p" style={{ width: '94%' }} /><i className="sp-p" style={{ width: '88%' }} /><i className="sp-p" style={{ width: '64%' }} /><span className="sp-btn sp-cta" /></div>
        <div className="sp-hero-img" />
      </div>
      <div className="sp-cards">{[0, 1, 2].map((n) => <div className="sp-card" key={n}><b /><i style={{ width: '60%' }} /><i style={{ width: '88%' }} /><i style={{ width: '72%' }} /></div>)}</div>
      <div className="sp-logos">{[0, 1, 2, 3, 4].map((n) => <span key={n} />)}</div>
    </div>
  )
}

export function ChannelPreview(props: ChannelPreviewProps) {
  const { type, entry, color, radius, dark } = props
  if (type === 'website') {
    const left = entry === 'bottom-left'
    return (
      <div className="pv-site" data-entry={left ? 'bottom-left' : 'bottom-right'}>
        <div className="pv-site-bar" aria-hidden="true"><b /><b /><b /><span /></div>
        <SitePage accent={color} compact />
        <div className={`pv-panel${left ? ' left' : ''}`}><Chat {...props} /></div>
        <span aria-hidden="true" className={`pv-fab${left ? ' left' : ''}`} style={{ background: color }}>✉</span>
      </div>
    )
  }
  if (type === 'h5') {
    const drawer = entry === 'drawer'
    return (
      <div className="pv-phone" data-entry={drawer ? 'drawer' : 'fullscreen'}>
        {drawer && <SitePage accent={color} compact />}
        <div className={drawer ? 'pv-sheet' : 'pv-full'}><Chat {...props} radius={drawer ? 14 : 0} /></div>
      </div>
    )
  }
  // Channels without a runtime of their own yet: the plain chat card.
  return (
    <div className="channel-phone" style={{ borderRadius: (radius ?? 12) + 6, background: dark ? '#1c1c22' : undefined, color: dark ? '#eee' : undefined }}>
      <header style={{ background: color }}>{props.title}</header>
      <p className="bubble bot">{props.welcome}</p>
      <p className="bubble user">{props.userText}</p>
      {props.replyText && <p className="bubble bot">{props.replyText}</p>}
      {props.cardText && <p className="bubble bot">{props.cardText}</p>}
      {props.quick && props.quick.length > 0 && <p className="experience-quick">{props.quick.map((text) => <span key={text}>{text}</span>)}</p>}
    </div>
  )
}
