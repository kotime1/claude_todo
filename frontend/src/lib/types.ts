export type Kind = 'check' | 'bullet'

export interface TabRow {
  id: string
  name: string
  color: string | null
  icon: string | null
  order_key: string
  archived: number
  ai_policy: 'inherit' | 'never'
}

export interface Item {
  id: string
  list_id: string
  parent_id: string | null
  kind: Kind
  text: string
  done: number
  collapsed: number
  depth: number
  has_children: number
  user_priority: number | null
  user_effort_min: number | null
  user_due: string | null
  ai_priority: number | null
  ai_effort_min: number | null
  ai_confidence: number | null
  ai_rationale: string | null
  ai_status: 'suggested' | 'accepted' | 'dismissed' | null
}

export interface OutlineData {
  list: TabRow
  items: Item[]
}

export interface Settings {
  schema_version: number
  appearance: {
    theme: 'system' | 'light' | 'dark'
    accent: string
    density: 'compact' | 'comfortable' | 'spacious'
    font_family: 'system' | 'serif' | 'mono'
    font_size_px: number
  }
  keybindings: Record<string, string>
  ai: {
    enabled: boolean
    provider: string
    fast_model: string
    plan_model: string
    features: { suggestions: boolean; effort_and_priority: boolean; plans: boolean }
    min_confidence: number
    monthly_cap_usd: number
  }
}

export interface Snapshot {
  lists: TabRow[]
  can_undo: boolean
  can_redo: boolean
  outline?: OutlineData | null
  created?: string
  changed?: boolean
}

export interface State extends Snapshot {
  settings: Settings
}

export interface AIStatus {
  enabled: boolean
  has_key: boolean
  ready: boolean
  key_hint: string | null
  month_spend_usd: number
  monthly_cap_usd: number
  tokens_this_month: { input: number; output: number; calls: number }
}

export interface AuditEntry {
  id: number
  ts: string
  model: string
  feature: string
  tokens_in: number | null
  tokens_out: number | null
  cost_usd: number
  decision: string | null
  note: string | null
}

export interface PlanProposal {
  audit_id: number
  source_text: string
  steps: string[]
}
