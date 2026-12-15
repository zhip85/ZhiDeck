import type { SidebarCardSettings } from '../../types'

export type PlatformSettings = { sidebar_cards: SidebarCardSettings; row_version: number }
export type PlatformSettingsDraft = { base: PlatformSettings; cards: SidebarCardSettings }
