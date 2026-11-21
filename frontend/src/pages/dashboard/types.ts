export type DashboardOrganization = {
  id: string
  name: string
  parent_id: string | null
  depth: number
}

export type DashboardAssistantOption = {
  id: string
  name: string
  status: string
  organization_id: string
  organization_ids: string[]
}

export type DashboardFilters = {
  timezone: string
  organizations: DashboardOrganization[]
  assistants: DashboardAssistantOption[]
}

export type DashboardDay = {
  day: string
  conversations: number
  ended: number
  resolved: number
  handoff: number
  abandoned: number
  active_users: number
  points: string
  call_count: number
  success_count: number
  success_rate: number | null
  average_first_token_ms: number | null
}

export type DashboardAssistant = {
  id: string
  name: string
  status: string
  organization_id: string
  conversations: number
  ended: number
  resolved: number
  handoff: number
  abandoned: number
  active_users: number
  points: string
  call_count: number
  success_count: number
  success_rate: number | null
  resolution_rate: number | null
  average_first_token_ms: number | null
  average_response_ms?: number | null
  points_per_call?: string | null
  trend: number[]
}

export type DashboardMetric = Omit<DashboardDay, 'day'>

export type DashboardOverview = {
  timezone: string
  start_date: string
  end_date: string
  current: DashboardMetric
  previous: DashboardMetric
  daily: DashboardDay[]
  top_assistants: DashboardAssistant[]
  recent_activity: {
    id: string
    action: string
    description: string
    actor_name: string
    created_at: string
  }[]
}

export type DashboardReport = {
  timezone: string
  start_date: string
  end_date: string
  daily: DashboardDay[]
  assistants: DashboardAssistant[]
}

export type AssistantDashboard = {
  timezone: string
  month: DashboardAssistant
  previous_month: DashboardAssistant | null
  trend: DashboardDay[]
}

export type RangePreset = 'today' | '7d' | '30d' | '90d' | 'custom'
