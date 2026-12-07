<script lang="ts">
  import { tick } from 'svelte'
  import type { TabRow } from '../lib/types'

  interface Props {
    lists: TabRow[]
    currentId: string | null
    onOpen: (id: string) => void
    onCreate: (name: string) => void
    onUpdate: (id: string, patch: Record<string, unknown>) => void
    onMove: (id: string, afterId: string | null) => void
  }
  let { lists, currentId, onOpen, onCreate, onUpdate, onMove }: Props = $props()

  const COLORS = ['#e5484d', '#f76b15', '#e5a000', '#30a46c', '#0091ff', '#8e4ec6', '#6a7078']

  let renamingId = $state<string | null>(null)
  let adding = $state(false)
  let menuFor = $state<string | null>(null)
  let draggedId = $state<string | null>(null)
  let overId = $state<string | null>(null)
  let editor = $state<HTMLInputElement>()

  async function startRename(id: string) {
    menuFor = null
    renamingId = id
    await tick()
    editor?.select()
  }

  async function startAdd() {
    adding = true
    await tick()
    editor?.focus()
  }

  // Enter submits and removes the input, and removing a focused input fires blur, which
  // would submit a second time. Each finish is therefore a no-op once its mode has ended.
  function finishRename(tab: TabRow, value: string) {
    if (renamingId !== tab.id) return
    renamingId = null
    const name = value.trim()
    if (name && name !== tab.name) onUpdate(tab.id, { name })
  }

  function finishAdd(value: string) {
    if (!adding) return
    adding = false
    const name = value.trim()
    if (name) onCreate(name)
  }

  function editKey(e: KeyboardEvent, done: (v: string) => void, cancel: () => void) {
    if (e.key === 'Enter') {
      e.preventDefault()
      done((e.currentTarget as HTMLInputElement).value)
    } else if (e.key === 'Escape') {
      e.preventDefault()
      cancel()
    }
  }

  function drop(targetId: string) {
    const moving = draggedId
    draggedId = overId = null
    if (!moving || moving === targetId) return
    const others = lists.filter((t) => t.id !== moving)
    const i = others.findIndex((t) => t.id === targetId)
    // Dropped on a tab: place the dragged tab immediately before it.
    onMove(moving, i > 0 ? (others[i - 1]?.id ?? null) : null)
  }

  const current = $derived(lists.find((t) => t.id === menuFor))
</script>

<svelte:window onclick={() => (menuFor = null)} />

<nav class="tabs" aria-label="Lists">
  <div class="strip" role="tablist">
    {#each lists as tab, i (tab.id)}
      {#if renamingId === tab.id}
        <input
          class="edit"
          bind:this={editor}
          value={tab.name}
          maxlength="80"
          aria-label="Tab name"
          onkeydown={(e) => editKey(e, (v) => finishRename(tab, v), () => (renamingId = null))}
          onblur={(e) => finishRename(tab, e.currentTarget.value)}
        />
      {:else}
        <div
          class="tab"
          class:active={tab.id === currentId}
          class:over={overId === tab.id && draggedId !== tab.id}
          role="presentation"
          draggable="true"
          ondragstart={() => (draggedId = tab.id)}
          ondragend={() => (draggedId = overId = null)}
          ondragover={(e) => {
            e.preventDefault()
            overId = tab.id
          }}
          ondrop={(e) => {
            e.preventDefault()
            drop(tab.id)
          }}
        >
          <button
            role="tab"
            aria-selected={tab.id === currentId}
            title={i < 9 ? `Ctrl+${i + 1}` : undefined}
            onclick={() => onOpen(tab.id)}
            ondblclick={() => startRename(tab.id)}
          >
            {#if tab.color}<span class="dot" style:--c={tab.color}></span>{/if}
            {#if tab.icon}<span aria-hidden="true">{tab.icon}</span>{/if}
            <span class="name">{tab.name}</span>
          </button>
          {#if tab.id === currentId}
            <button
              class="more"
              aria-label="Tab options"
              aria-haspopup="menu"
              onclick={(e) => {
                e.stopPropagation()
                menuFor = menuFor === tab.id ? null : tab.id
              }}>⋯</button
            >
          {/if}
        </div>
      {/if}
    {/each}

    {#if adding}
      <input
        class="edit"
        bind:this={editor}
        placeholder="Tab name"
        maxlength="80"
        aria-label="New tab name"
        onkeydown={(e) => editKey(e, finishAdd, () => (adding = false))}
        onblur={(e) => finishAdd(e.currentTarget.value)}
      />
    {:else}
      <button class="add" title="New tab" aria-label="New tab" onclick={startAdd}>+</button>
    {/if}
  </div>

  {#if current}
    <div class="menu" role="menu" tabindex="-1" onclick={(e) => e.stopPropagation()} onkeydown={(e) => e.key === 'Escape' && (menuFor = null)}>
      <button role="menuitem" onclick={() => startRename(current.id)}>Rename</button>
      <div class="swatches" aria-label="Tab colour">
        {#each COLORS as c}
          <button
            class="swatch"
            style:--c={c}
            aria-label={`Colour ${c}`}
            aria-pressed={current.color === c}
            onclick={() => onUpdate(current.id, { color: c })}
          ></button>
        {/each}
        <button class="swatch none" aria-label="No colour" onclick={() => onUpdate(current.id, { clear: ['color'] })}>∅</button>
      </div>
      <button
        role="menuitemcheckbox"
        aria-checked={current.ai_policy === 'never'}
        onclick={() => onUpdate(current.id, { ai_policy: current.ai_policy === 'never' ? 'inherit' : 'never' })}
      >
        {current.ai_policy === 'never' ? '✓ ' : ''}Never send to AI
      </button>
      <button
        role="menuitem"
        disabled={lists.length < 2}
        title={lists.length < 2 ? 'You need at least one open tab' : ''}
        onclick={() => {
          menuFor = null
          onUpdate(current.id, { archived: true })
        }}>Archive tab</button
      >
    </div>
  {/if}
</nav>

<style>
  .tabs { position: relative; min-width: 0; flex: 1; }
  .strip { display: flex; align-items: flex-end; gap: 2px; overflow-x: auto; scrollbar-width: thin; }
  .tab {
    display: flex; align-items: center; border-radius: var(--radius) var(--radius) 0 0;
    border-bottom: 2px solid transparent; flex: none;
  }
  .tab.active { border-bottom-color: var(--accent); background: var(--surface-2); }
  .tab.over { box-shadow: -3px 0 0 var(--accent); }
  .tab > button[role='tab'] {
    background: none; border: 0; padding: 8px 12px; cursor: pointer; display: flex;
    align-items: center; gap: 6px; color: var(--text-dim); max-width: 220px;
  }
  .tab.active > button[role='tab'] { color: var(--text); font-weight: 600; }
  .tab:not(.active):hover { background: var(--surface-2); }
  .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--c, var(--accent)); flex: none; }
  .more, .add {
    background: none; border: 0; cursor: pointer; color: var(--text-dim);
    border-radius: 6px; padding: 2px 6px; margin-right: 4px;
  }
  .add { font-size: 1.2em; padding: 4px 10px; margin: 0 0 3px 4px; }
  .more:hover, .add:hover { background: var(--border); color: var(--text); }
  .edit {
    font: inherit; padding: 6px 10px; margin: 0 0 3px; border: 1px solid var(--accent);
    border-radius: 6px; background: var(--surface); color: var(--text); width: 150px; flex: none;
  }
  .menu {
    position: absolute; z-index: 20; top: 100%; margin-top: 4px; min-width: 200px;
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    box-shadow: var(--shadow); padding: 4px; display: flex; flex-direction: column;
  }
  .menu > button {
    text-align: left; background: none; border: 0; padding: 8px 10px; cursor: pointer;
    border-radius: 6px;
  }
  .menu > button:hover:not(:disabled) { background: var(--surface-2); }
  .menu > button:disabled { opacity: 0.4; cursor: default; }
  .swatches { display: flex; gap: 6px; padding: 6px 10px; }
  .swatch {
    width: 18px; height: 18px; border-radius: 50%; border: 2px solid transparent; cursor: pointer;
    background: var(--c, transparent); padding: 0; line-height: 1; font-size: 11px; color: var(--text-dim);
  }
  .swatch[aria-pressed='true'] { border-color: var(--text); }
  .swatch.none { border-color: var(--border); background: none; }
</style>
