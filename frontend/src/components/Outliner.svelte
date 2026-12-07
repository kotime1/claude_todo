<script lang="ts">
  import { tick, onMount } from 'svelte'
  import { api, ApiError } from '../lib/api'
  import { matches } from '../lib/keys'
  import type { Item, OutlineData, Settings, Snapshot } from '../lib/types'
  import Row from './Row.svelte'
  import PlanDialog from './PlanDialog.svelte'
  import type { PlanProposal } from '../lib/types'

  interface Props {
    outline: OutlineData
    settings: Settings
    focusId: string | null
    run: <T>(work: () => Promise<T>) => Promise<T | undefined>
    onSnapshot: (s: Snapshot) => void
    onUpdated: (item: Item, flags: { can_undo: boolean; can_redo: boolean }) => void
    onFocused: () => void
    aiReady: boolean
    onNotice: (message: string) => void
  }
  let { outline, settings, focusId, run, onSnapshot, onUpdated, onFocused, aiReady, onNotice }: Props =
    $props()

  let host = $state<HTMLElement>()
  let draft = $state('')
  let draftInput = $state<HTMLInputElement>()
  let draftKind = $state<'check' | 'bullet'>('check')

  const listId = $derived(outline.list.id)

  /** Items hidden because an ancestor is collapsed. */
  const visible = $derived.by(() => {
    const out: Item[] = []
    let hideBelow: number | null = null
    for (const item of outline.items) {
      if (hideBelow !== null) {
        if (item.depth > hideBelow) continue
        hideBelow = null
      }
      out.push(item)
      if (item.collapsed && item.has_children) hideBelow = item.depth
    }
    return out
  })

  const doneCount = $derived(outline.items.filter((i) => i.kind === 'check' && i.done).length)
  const checkCount = $derived(outline.items.filter((i) => i.kind === 'check').length)

  async function focusRow(id: string, atEnd = true) {
    await tick()
    const el = host?.querySelector<HTMLInputElement>(`[data-id="${CSS.escape(id)}"] input.text`)
    if (!el) return
    el.focus()
    if (atEnd) el.setSelectionRange(el.value.length, el.value.length)
  }

  $effect(() => {
    if (focusId) {
      void focusRow(focusId)
      onFocused()
    }
  })

  onMount(() => {
    // A fresh tab: put the cursor where typing starts.
    if (outline.items.length === 0) draftInput?.focus()
  })

  /** Apply a snapshot, then move the cursor to the given item once it has rendered. */
  async function commit(s: Snapshot | undefined, focus?: string) {
    if (!s) return
    onSnapshot(s)
    if (focus) await focusRow(focus)
  }

  async function addAfter(item: Item | null, text = '', kind?: 'check' | 'bullet') {
    const s = await run(() =>
      api.addNode(listId, text, {
        kind: kind ?? item?.kind ?? 'check',
        parentId: item ? item.parent_id : null,
        afterId: item?.id ?? null,
      }),
    )
    await commit(s, s?.created)
  }

  async function addChild(item: Item) {
    const s = await run(() => api.addNode(listId, '', { kind: item.kind, parentId: item.id }))
    await commit(s, s?.created)
  }

  /** Where the cursor goes after the item at index i is removed. */
  function neighbour(item: Item): string | undefined {
    const i = visible.findIndex((v) => v.id === item.id)
    return (visible[i - 1] ?? visible[i + 1])?.id
  }

  async function onRowKey(e: KeyboardEvent, item: Item) {
    const k = settings.keybindings
    const input = e.currentTarget as HTMLInputElement
    if (e.isComposing) return

    if (matches(e, k.toggle_done)) {
      e.preventDefault()
      if (item.kind === 'check') {
        const cascade = item.has_children === 1
        await commit(await run(() => api.setDone(item.id, !item.done, cascade)), item.id)
      }
    } else if (matches(e, k.new_sibling)) {
      e.preventDefault()
      if (input.value === '' && item.parent_id !== null) {
        // Enter on an empty nested row leaves the nesting, like a word processor.
        await commit(await run(() => api.outdent(item.id)), item.id)
      } else {
        await addAfter(item)
      }
    } else if (matches(e, 'Shift+Enter')) {
      e.preventDefault()
      await addChild(item)
    } else if (matches(e, k.indent)) {
      e.preventDefault()
      await commit(await run(() => api.indent(item.id)), item.id)
    } else if (matches(e, k.outdent)) {
      e.preventDefault()
      await commit(await run(() => api.outdent(item.id)), item.id)
    } else if (matches(e, 'Alt+ArrowUp')) {
      e.preventDefault()
      await commit(await run(() => api.moveSibling(item.id, -1)), item.id)
    } else if (matches(e, 'Alt+ArrowDown')) {
      e.preventDefault()
      await commit(await run(() => api.moveSibling(item.id, 1)), item.id)
    } else if (matches(e, 'ArrowUp') || matches(e, 'ArrowDown')) {
      const i = visible.findIndex((v) => v.id === item.id)
      const next = visible[i + (e.key === 'ArrowUp' ? -1 : 1)]
      e.preventDefault()
      if (next) await focusRow(next.id)
      else if (e.key === 'ArrowDown') draftInput?.focus()
    } else if (matches(e, 'Backspace') && input.value === '') {
      e.preventDefault()
      if (item.has_children) return // never delete a branch with one stray keypress
      const target = neighbour(item)
      await commit(await run(() => api.deleteNode(item.id)), target)
    } else if (matches(e, 'Ctrl+Backspace') || matches(e, 'Ctrl+Delete')) {
      e.preventDefault()
      const target = neighbour(item)
      await commit(await run(() => api.deleteNode(item.id)), target)
    } else if (matches(e, 'Ctrl+.')) {
      e.preventDefault()
      if (item.has_children) {
        await commit(await run(() => api.setCollapsed(item.id, !item.collapsed)), item.id)
      }
    } else if (matches(e, 'Ctrl+Shift+B')) {
      e.preventDefault()
      const kind = item.kind === 'check' ? 'bullet' : 'check'
      await changeKind(item, kind)
    }
  }

  async function changeKind(item: Item, kind: 'check' | 'bullet') {
    const r = await run(() => api.updateNode(item.id, { kind }))
    if (r) onUpdated(r.node, r)
  }

  /** `[] ` and `- ` at the start of a row convert it to a checkbox or bullet. */
  async function onRowInput(e: Event, item: Item) {
    const input = e.currentTarget as HTMLInputElement
    const v = input.value
    const pick = v.startsWith('[] ') ? 'check' : v.startsWith('- ') ? 'bullet' : null
    const text = pick ? v.slice(pick === 'check' ? 3 : 2) : v
    if (pick && item.kind !== pick) {
      const r = await run(() => api.updateNode(item.id, { kind: pick, text }))
      if (r) {
        onUpdated(r.node, r)
        await focusRow(item.id)
      }
      return
    }
    if (pick) input.value = text
    await saveText(item, text)
  }

  // ---- AI. Every request starts from a click. Nothing here runs by itself.
  let busyId = $state<string | null>(null)
  let plan = $state<{ nodeId: string; proposal: PlanProposal } | null>(null)
  let applying = $state(false)
  let complex = $state<Record<string, boolean>>({})

  // Asked of the backend's local, free check (no network). Cached per text so typing in one
  // row does not re-ask for the others.
  const asked = new Map<string, boolean>()
  $effect(() => {
    if (!aiReady) {
      complex = {}
      return
    }
    for (const item of outline.items) {
      const text = item.text
      const known = asked.get(text)
      if (known !== undefined) {
        if (complex[item.id] !== known) complex[item.id] = known
        continue
      }
      if (text.trim().split(/\s+/).length < 3) continue
      asked.set(text, false)
      api
        .aiIsComplex(text)
        .then((v) => {
          asked.set(text, v)
          for (const i of outline.items) if (i.text === text) complex[i.id] = v
        })
        .catch(() => asked.delete(text))
    }
  })

  /** Show a failed AI call's reason. A "skipped" item is not an error worth alarming about. */
  function aiFailed(e: unknown) {
    onNotice(e instanceof ApiError ? e.message : 'The AI request failed.')
  }

  async function estimate(item: Item) {
    if (busyId) return
    busyId = item.id
    try {
      const r = await api.aiEstimate(item.id)
      onUpdated(r.node, { can_undo: true, can_redo: false })
      if (!r.shown) onNotice('The AI was not confident enough to suggest anything.')
    } catch (e) {
      aiFailed(e)
    } finally {
      busyId = null
    }
  }

  async function resolve(item: Item, action: 'accept' | 'dismiss') {
    try {
      const r = await api.aiResolveEstimate(item.id, action)
      onUpdated(r.node, r)
    } catch (e) {
      aiFailed(e)
    }
  }

  async function startPlan(item: Item) {
    if (busyId) return
    busyId = item.id
    try {
      plan = { nodeId: item.id, proposal: await api.aiProposePlan(item.id) }
    } catch (e) {
      aiFailed(e)
    } finally {
      busyId = null
    }
  }

  async function applyPlan(chosen: number[]) {
    if (!plan || applying) return
    applying = true
    try {
      const r = await api.aiApplyPlan(plan.nodeId, plan.proposal.audit_id, chosen)
      plan = null
      onSnapshot(r)
    } catch (e) {
      aiFailed(e)
    } finally {
      applying = false
    }
  }

  async function cancelPlan() {
    const p = plan
    plan = null
    if (p) await api.aiDismissPlan(p.proposal.audit_id).catch(() => undefined)
  }

  const pending = new Map<string, ReturnType<typeof setTimeout>>()

  function saveText(item: Item, text: string) {
    clearTimeout(pending.get(item.id))
    pending.set(
      item.id,
      setTimeout(async () => {
        pending.delete(item.id)
        const r = await run(() => api.updateNode(item.id, { text }))
        if (r) onUpdated(r.node, r)
      }, 250),
    )
  }

  async function flush(item: Item, text: string) {
    if (!pending.has(item.id)) return
    clearTimeout(pending.get(item.id))
    pending.delete(item.id)
    const r = await run(() => api.updateNode(item.id, { text }))
    if (r) onUpdated(r.node, r)
  }

  async function toggle(item: Item, done: boolean) {
    await commit(await run(() => api.setDone(item.id, done, item.has_children === 1)))
  }

  async function collapse(item: Item) {
    await commit(await run(() => api.setCollapsed(item.id, !item.collapsed)))
  }

  async function submitDraft(e: KeyboardEvent) {
    if (e.isComposing) return
    if (e.key === 'Enter') {
      e.preventDefault()
      const text = draft
      if (text.trim() === '') return
      draft = ''
      const last = outline.items.filter((i) => i.depth === 0).at(-1) ?? null
      const kind = text.startsWith('- ') ? 'bullet' : text.startsWith('[] ') ? 'check' : draftKind
      const clean = text.replace(/^(- |\[\] )/, '')
      const s = await run(() =>
        api.addNode(listId, clean, { kind, parentId: null, afterId: last?.id ?? null }),
      )
      if (s) onSnapshot({ ...s, created: undefined })
      else draft = text
    } else if (e.key === 'ArrowUp') {
      const last = visible.at(-1)
      if (last) {
        e.preventDefault()
        await focusRow(last.id)
      }
    }
  }
</script>

<section class="outliner" bind:this={host} aria-label={outline.list.name}>
  <header class="title">
    <h1>{outline.list.name}</h1>
    {#if checkCount > 0}
      <span class="count">{doneCount} of {checkCount} done</span>
    {/if}
  </header>

  <ul class="rows" role="tree">
    {#each visible as item (item.id)}
      <Row
        {item}
        onKey={(e) => onRowKey(e, item)}
        onInput={(e) => onRowInput(e, item)}
        onBlur={(text) => flush(item, text)}
        onToggle={(done) => toggle(item, done)}
        onCollapse={() => collapse(item)}
        {aiReady}
        showPlan={aiReady && item.kind === 'check' && complex[item.id] === true}
        busy={busyId !== null}
        onEstimate={() => estimate(item)}
        onResolve={(a) => resolve(item, a)}
        onPlan={() => startPlan(item)}
      />
    {/each}
  </ul>

  <div class="draft">
    <button
      class="kind"
      title={draftKind === 'check' ? 'New items are checkboxes (click to switch to bullets)' : 'New items are bullets (click to switch to checkboxes)'}
      aria-label="Toggle new item type"
      onclick={() => (draftKind = draftKind === 'check' ? 'bullet' : 'check')}
    >
      {draftKind === 'check' ? '☐' : '•'}
    </button>
    <input
      bind:this={draftInput}
      bind:value={draft}
      class="text"
      placeholder={outline.items.length === 0 ? 'Add your first item and press Enter' : 'Add an item…'}
      maxlength="2000"
      aria-label="New item"
      onkeydown={submitDraft}
    />
  </div>

  {#if outline.items.length === 0}
    <p class="hint">
      Enter adds an item · Tab nests · Shift+Tab un-nests · Ctrl+Enter completes<br />
      Type <kbd>- </kbd> for a bullet or <kbd>[] </kbd> for a checkbox
    </p>
  {/if}
</section>

{#if plan}
  <PlanDialog plan={plan.proposal} working={applying} onApply={applyPlan} onCancel={cancelPlan} />
{/if}

<style>
  .outliner { max-width: 760px; margin: 0 auto; padding: 24px 20px 80px; }
  .title { display: flex; align-items: baseline; gap: 12px; margin-bottom: 12px; }
  h1 { font-size: 1.6em; margin: 0; font-weight: 650; letter-spacing: -0.01em; }
  .count { color: var(--text-dim); font-size: 0.85em; }
  .rows { list-style: none; margin: 0; padding: 0; }
  .draft { display: flex; align-items: center; gap: 4px; padding: var(--row-pad) 0; }
  .kind {
    width: 26px; height: 26px; border: 0; background: none; cursor: pointer;
    color: var(--text-dim); border-radius: 6px; font-size: 1.1em; flex: none;
  }
  .kind:hover { background: var(--surface-2); color: var(--text); }
  .text {
    flex: 1; border: 0; background: none; font: inherit; color: var(--text);
    padding: 4px 6px; border-radius: 6px; min-width: 0;
  }
  .text::placeholder { color: var(--text-dim); }
  .text:focus { outline: none; background: var(--surface-2); }
  .hint { color: var(--text-dim); font-size: 0.85em; margin-top: 28px; line-height: 1.8; }
  kbd {
    background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px;
    padding: 0 5px; font-family: ui-monospace, Consolas, monospace; font-size: 0.9em;
  }
</style>
