<script lang="ts">
  import { onMount } from 'svelte'
  import { api, whenReady, ApiError } from './lib/api'
  import { matches } from './lib/keys'
  import type { AIStatus, Item, OutlineData, Settings, Snapshot, TabRow } from './lib/types'
  import Tabs from './components/Tabs.svelte'
  import Outliner from './components/Outliner.svelte'
  import SettingsPanel from './components/SettingsPanel.svelte'

  let ready = $state(false)
  let fatal = $state('')
  let toast = $state('')
  let toastTimer: ReturnType<typeof setTimeout> | undefined

  let settings = $state<Settings | null>(null)
  let lists = $state<TabRow[]>([])
  let outline = $state<OutlineData | null>(null)
  let canUndo = $state(false)
  let canRedo = $state(false)
  let showSettings = $state(false)
  let focusId = $state<string | null>(null)
  let ai = $state<AIStatus | null>(null)

  const currentId = $derived(outline?.list.id ?? null)

  function say(message: string) {
    toast = message
    clearTimeout(toastTimer)
    toastTimer = setTimeout(() => (toast = ''), 4000)
  }

  /** Run a backend call; show its error in a toast instead of losing it. */
  async function run<T>(work: () => Promise<T>): Promise<T | undefined> {
    try {
      return await work()
    } catch (e) {
      say(e instanceof ApiError ? e.message : 'Something went wrong.')
      return undefined
    }
  }

  function apply(s: Snapshot) {
    lists = s.lists
    canUndo = s.can_undo
    canRedo = s.can_redo
    if (s.outline !== undefined) outline = s.outline
  }

  function applyTheme(s: Settings) {
    const root = document.documentElement
    const dark =
      s.appearance.theme === 'dark' ||
      (s.appearance.theme === 'system' && matchMedia('(prefers-color-scheme: dark)').matches)
    root.dataset.theme = dark ? 'dark' : 'light'
    root.dataset.density = s.appearance.density
    root.dataset.font = s.appearance.font_family
    root.style.setProperty('--accent', s.appearance.accent)
    root.style.setProperty('--font-size', `${s.appearance.font_size_px}px`)
  }

  onMount(() => {
    const dark = matchMedia('(prefers-color-scheme: dark)')
    const onScheme = () => settings && applyTheme(settings)
    dark.addEventListener('change', onScheme)
    ;(async () => {
      try {
        await whenReady()
        const state = await api.getState()
        settings = state.settings
        applyTheme(state.settings)
        apply(state)
        void api.aiStatus().then((s) => (ai = s)).catch(() => undefined)
        if (state.lists.length === 0) {
          const first = await api.createList('Inbox')
          apply(first)
        }
        ready = true
      } catch (e) {
        fatal = e instanceof Error ? e.message : 'The app could not start.'
      }
    })()
    return () => dark.removeEventListener('change', onScheme)
  })

  async function openTab(id: string) {
    if (id === currentId) return
    const s = await run(() => api.getOutline(id))
    if (s) apply(s)
  }

  async function createTab(name: string) {
    const s = await run(() => api.createList(name, currentId ?? undefined))
    if (s) apply(s)
  }

  async function updateTab(id: string, patch: Record<string, unknown>) {
    const s = await run(() => api.updateList(id, patch))
    if (!s) return
    // Archiving the open tab: show a neighbour instead of a tab that is now hidden.
    if (id === currentId && s.lists.every((t) => t.id !== id)) {
      const next = s.lists[0]
      if (next) {
        const o = await run(() => api.getOutline(next.id))
        if (o) apply(o)
        return
      }
    }
    apply(s)
  }

  async function restoreTab(id: string) {
    const s = await run(() => api.updateList(id, { archived: false }))
    if (s) apply(s)
  }

  async function moveTab(id: string, afterId: string | null) {
    const s = await run(() => api.moveList(id, afterId, afterId === null ? 'start' : 'end'))
    if (s) apply(s)
  }

  async function saveSettings(next: Settings) {
    const r = await run(() => api.saveSettings(next))
    if (r) {
      settings = r.settings
      applyTheme(r.settings)
    }
  }

  async function undo(redo = false) {
    const s = await run(() => (redo ? api.redo(currentId) : api.undo(currentId)))
    if (!s) return
    apply(s)
    if (!s.changed) say(redo ? 'Nothing to redo.' : 'Nothing to undo.')
  }

  function onKey(e: KeyboardEvent) {
    if (!settings || showSettings) return
    const k = settings.keybindings
    if (matches(e, k.undo)) {
      e.preventDefault()
      void undo(false)
    } else if (matches(e, k.redo) || matches(e, 'Ctrl+Y')) {
      e.preventDefault()
      void undo(true)
    } else if (matches(e, k.next_tab) || matches(e, k.prev_tab)) {
      e.preventDefault()
      const i = lists.findIndex((t) => t.id === currentId)
      const step = matches(e, k.next_tab) ? 1 : -1
      const target = lists[(i + step + lists.length) % lists.length]
      if (target) void openTab(target.id)
    } else if (e.ctrlKey && !e.shiftKey && !e.altKey && /^[1-9]$/.test(e.key)) {
      const target = lists[Number(e.key) - 1]
      if (target) {
        e.preventDefault()
        void openTab(target.id)
      }
    }
  }

  // The outliner reports changes through these callbacks.
  function onSnapshot(s: Snapshot) {
    apply(s)
    if (s.created) focusId = s.created
  }
  function onUpdated(item: Item, flags: { can_undo: boolean; can_redo: boolean }) {
    canUndo = flags.can_undo
    canRedo = flags.can_redo
    if (outline) outline.items = outline.items.map((i) => (i.id === item.id ? { ...i, ...item } : i))
  }
</script>

<svelte:window onkeydown={onKey} />

{#if fatal}
  <main class="fatal" role="alert">
    <h1>tasktree could not start</h1>
    <p>{fatal}</p>
  </main>
{:else if !ready || !settings}
  <main class="loading" aria-busy="true">Loading…</main>
{:else}
  <div class="shell">
    <header class="top">
      <Tabs
        {lists}
        {currentId}
        onOpen={openTab}
        onCreate={createTab}
        onUpdate={updateTab}
        onMove={moveTab}
      />
      <div class="actions">
        <button class="icon" title="Undo ({settings.keybindings.undo})" disabled={!canUndo} onclick={() => undo(false)} aria-label="Undo">↶</button>
        <button class="icon" title="Redo ({settings.keybindings.redo})" disabled={!canRedo} onclick={() => undo(true)} aria-label="Redo">↷</button>
        <button class="icon" title="Settings" onclick={() => (showSettings = true)} aria-label="Settings">⚙</button>
      </div>
    </header>

    <main class="body">
      {#if outline}
        {#key outline.list.id}
          <Outliner
            {outline}
            {settings}
            {focusId}
            {run}
            {onSnapshot}
            {onUpdated}
            onFocused={() => (focusId = null)}
            aiReady={ai?.ready === true}
            onNotice={say}
          />
        {/key}
      {/if}
    </main>

    {#if showSettings}
      <SettingsPanel
        {settings}
        onSave={saveSettings}
        onRestore={restoreTab}
        onAiChanged={(s) => (ai = s)}
        onClose={() => (showSettings = false)}
      />
    {/if}

    {#if toast}
      <div class="toast" role="status">{toast}</div>
    {/if}
  </div>
{/if}

<style>
  .shell { display: flex; flex-direction: column; height: 100%; }
  .top {
    display: flex; align-items: center; gap: 8px; padding: 8px 12px 0;
    border-bottom: 1px solid var(--border); background: var(--bg);
  }
  .actions { margin-left: auto; display: flex; gap: 2px; padding-bottom: 6px; }
  .icon {
    background: none; border: 0; border-radius: var(--radius); width: 32px; height: 32px;
    cursor: pointer; color: var(--text-dim); font-size: 1.1em;
  }
  .icon:hover:not(:disabled) { background: var(--surface-2); color: var(--text); }
  .icon:disabled { opacity: 0.35; cursor: default; }
  .body { flex: 1; overflow-y: auto; }
  .loading, .fatal { display: grid; place-content: center; height: 100%; text-align: center; color: var(--text-dim); }
  .fatal h1 { color: var(--danger); font-size: 1.3em; }
  .toast {
    position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%);
    background: var(--text); color: var(--bg); padding: 8px 16px;
    border-radius: var(--radius); box-shadow: var(--shadow); max-width: 80vw;
  }
</style>
