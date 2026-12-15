export const taskPath = '/api/v1/device-tasks'
export const pendingConfirmationsPath = '/api/v1/cross-end/confirmations?status=pending'
export const tasksPath = taskPath + '?limit=10'
export type Task = { id: string; kind: string; status: string; status_label: string; result: Record<string, unknown> | null; reason: string | null }
export type Confirmation = { id: string; task_id: string; action_kind: string; summary: string; expires_at: string }
export type TaskPage = { items: Task[]; total: number }
