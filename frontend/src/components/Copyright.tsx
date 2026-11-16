// 版权标识：LICENSE 条款 2 要求保留，不翻译、不做成可配置项。
export function Copyright({ className = '' }: { className?: string }) {
  return <small className={`copyright-line ${className}`.trim()}>© 2026 LiZhi (Li Zhi) · BeeWork</small>
}
