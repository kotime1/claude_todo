/**
 * Thin typed wrapper over the Python bridge (window.pywebview.api).
 *
 * Every bridge method resolves to { ok: true, data } or { ok: false, error }. Errors are
 * surfaced to the caller, never swallowed. There is no network access from the page, so
 * this bridge is the only way anything reaches the database.
 */
import type { AIStatus, AuditEntry, Item, PlanProposal, Settings, Snapshot, State } from './types'

type Ok<T> = { ok: true; data: T }
type Err = { ok: false; error: string; code?: string }

interface Bridge {
  [method: string]: (...args: unknown[]) => Promise<Ok<unknown> | Err>
}

declare global {
  interface Window {
    pywebview?: { api: Bridge }
  }
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string = 'error',
  ) {
    super(message)
  }
}

function bridge(): Bridge {
  const api = window.pywebview?.api
  if (!api) throw new ApiError('The app backend is not connected.')
  return api
}

export function whenReady(): Promise<void> {
  if (window.pywebview?.api) return Promise.resolve()
  return new Promise((resolve) =>
    window.addEventListener('pywebviewready', () => resolve(), { once: true }),
  )
}

async function call<T>(method: string, ...args: unknown[]): Promise<T> {
  const fn = bridge()[method]
  if (!fn) throw new ApiError(`Unknown action: ${method}`)
  const res = await fn(...args)
  if (!res.ok) throw new ApiError(res.error, res.code)
  return res.data as T
}

export const api = {
  getState: () => call<State>('get_state'),
  getOutline: (listId: string) => call<Snapshot>('get_outline', listId),
  listArchived: () => call<import('./types').TabRow[]>('list_archived'),
  createList: (name: string, afterId?: string) => call<Snapshot>('create_list', name, afterId ?? null),
  updateList: (listId: string, patch: Record<string, unknown>) =>
    call<Snapshot>('update_list', listId, patch),
  moveList: (listId: string, afterId: string | null, at: 'start' | 'end' = 'end') =>
    call<Snapshot>('move_list', listId, afterId, at),
  addNode: (
    listId: string,
    text = '',
    opts: { kind?: 'check' | 'bullet'; parentId?: string | null; afterId?: string | null } = {},
  ) =>
    call<Snapshot>(
      'add_node',
      listId,
      text,
      opts.kind ?? 'check',
      opts.parentId ?? null,
      opts.afterId ?? null,
    ),
  updateNode: (id: string, patch: Record<string, unknown>) =>
    call<{ node: Item; can_undo: boolean; can_redo: boolean }>('update_node', id, patch),
  setDone: (id: string, done: boolean, cascade = false) =>
    call<Snapshot>('set_done', id, done, cascade),
  setCollapsed: (id: string, collapsed: boolean) => call<Snapshot>('set_collapsed', id, collapsed),
  deleteNode: (id: string) => call<Snapshot>('delete_node', id),
  indent: (id: string) => call<Snapshot>('indent', id),
  outdent: (id: string) => call<Snapshot>('outdent', id),
  moveSibling: (id: string, direction: -1 | 1) => call<Snapshot>('move_sibling', id, direction),
  undo: (currentListId: string | null) => call<Snapshot>('undo', currentListId),
  redo: (currentListId: string | null) => call<Snapshot>('redo', currentListId),
  saveSettings: (settings: Settings) =>
    call<{ settings: Settings }>('save_settings', settings),

  // ---- AI (every call is opt-in; the backend refuses when AI is off or the tab is private)
  aiStatus: () => call<AIStatus>('ai_status'),
  setApiKey: (key: string) => call<AIStatus>('set_api_key', key),
  removeApiKey: () => call<AIStatus>('remove_api_key'),
  aiAudit: (limit = 30) => call<AuditEntry[]>('ai_audit', limit),
  aiIsComplex: (text: string) => call<boolean>('ai_is_complex', text),
  aiEstimate: (id: string) =>
    call<{ shown: boolean; reason?: string; node: Item }>('ai_estimate', id),
  aiResolveEstimate: (id: string, action: 'accept' | 'dismiss') =>
    call<{ node: Item; can_undo: boolean; can_redo: boolean }>('ai_resolve_estimate', id, action),
  aiProposePlan: (id: string) => call<PlanProposal>('ai_propose_plan', id),
  aiApplyPlan: (id: string, auditId: number, chosen: number[]) =>
    call<Snapshot & { added: number }>('ai_apply_plan', id, auditId, chosen),
  aiDismissPlan: (auditId: number) => call<{ dismissed: boolean }>('ai_dismiss_plan', auditId),
}
