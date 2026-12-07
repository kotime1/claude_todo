<script lang="ts">
  import type { Item } from '../lib/types'

  interface Props {
    item: Item
    aiReady: boolean
    showPlan: boolean
    busy: boolean
    onKey: (e: KeyboardEvent) => void
    onInput: (e: Event) => void
    onBlur: (text: string) => void
    onToggle: (done: boolean) => void
    onCollapse: () => void
    onEstimate: () => void
    onResolve: (action: 'accept' | 'dismiss') => void
    onPlan: () => void
  }
  let {
    item,
    aiReady,
    showPlan,
    busy,
    onKey,
    onInput,
    onBlur,
    onToggle,
    onCollapse,
    onEstimate,
    onResolve,
    onPlan,
  }: Props = $props()

  const PRIORITY = ['', 'P1', 'P2', 'P3', 'P4']

  function human(min: number): string {
    if (min < 60) return `${min} min`
    const h = min / 60
    return h < 8 ? `${Number.isInteger(h) ? h : h.toFixed(1)} h` : `${Math.round(min / 480)} d`
  }

  const suggested = $derived(item.ai_status === 'suggested')
  // Only offer to estimate an item that has something to estimate and no values yet.
  const canEstimate = $derived(
    aiReady &&
      item.kind === 'check' &&
      item.text.trim().split(/\s+/).length > 2 &&
      !suggested &&
      !(item.user_priority && item.user_effort_min),
  )
</script>

<li
  class="row"
  class:done={item.done === 1}
  data-id={item.id}
  role="treeitem"
  aria-level={item.depth + 1}
  aria-selected="false"
  aria-expanded={item.has_children ? item.collapsed === 0 : undefined}
  style:--depth={item.depth}
>
  <button
    class="twisty"
    class:hidden={!item.has_children}
    tabindex="-1"
    aria-label={item.collapsed ? 'Expand' : 'Collapse'}
    onclick={onCollapse}>{item.collapsed ? '▸' : '▾'}</button
  >

  {#if item.kind === 'check'}
    <input
      class="box"
      type="checkbox"
      checked={item.done === 1}
      aria-label="Done"
      onchange={(e) => onToggle(e.currentTarget.checked)}
    />
  {:else}
    <span class="bullet" aria-hidden="true">•</span>
  {/if}

  <!-- Text is only ever bound as a value, never inserted as HTML. -->
  <input
    class="text"
    type="text"
    value={item.text}
    maxlength="2000"
    spellcheck="true"
    aria-label="Item text"
    onkeydown={onKey}
    oninput={onInput}
    onblur={(e) => onBlur(e.currentTarget.value)}
  />

  {#if item.user_priority}
    <span class="chip p{item.user_priority}" title="Priority">{PRIORITY[item.user_priority]}</span>
  {/if}
  {#if item.user_effort_min}
    <span class="chip" title="Estimated effort">{human(item.user_effort_min)}</span>
  {/if}
  {#if item.user_due}
    <span class="chip" title="Due">{item.user_due}</span>
  {/if}

  {#if suggested}
    <!-- A suggestion is visibly different from the user's own values and needs a decision. -->
    <span class="suggest" role="group" aria-label="AI suggestion">
      <span class="tag" title={item.ai_rationale ?? ''}>
        ✨ {item.ai_priority ? PRIORITY[item.ai_priority] : ''}
        {item.ai_effort_min ? human(item.ai_effort_min) : ''}
      </span>
      <button class="ok" title="Use this" aria-label="Accept suggestion" onclick={() => onResolve('accept')}>✓</button>
      <button class="no" title="Dismiss" aria-label="Dismiss suggestion" onclick={() => onResolve('dismiss')}>✕</button>
    </span>
  {:else if aiReady}
    <span class="tools">
      {#if canEstimate}
        <button class="ai" disabled={busy} title="Estimate priority and effort" aria-label="Estimate with AI" onclick={onEstimate}>⚡</button>
      {/if}
      {#if showPlan}
        <button class="ai" disabled={busy} title="Break into steps" aria-label="Plan with AI" onclick={onPlan}>✨</button>
      {/if}
    </span>
  {/if}
</li>

<style>
  .row {
    display: flex; align-items: center; gap: 4px;
    padding: var(--row-pad) 0 var(--row-pad) calc(var(--depth) * var(--indent));
    border-radius: var(--radius);
  }
  .row:hover { background: color-mix(in srgb, var(--surface-2) 60%, transparent); }
  .twisty {
    width: 18px; height: 22px; border: 0; background: none; cursor: pointer;
    color: var(--text-dim); font-size: 0.8em; padding: 0; flex: none;
  }
  .twisty.hidden { visibility: hidden; }
  .box {
    appearance: none; width: 18px; height: 18px; flex: none; margin: 0 4px 0 0; cursor: pointer;
    border: 1.5px solid var(--text-dim); border-radius: 5px; background: var(--surface);
    display: grid; place-content: center; transition: background 0.12s, border-color 0.12s;
  }
  .box:hover { border-color: var(--accent); }
  .box:checked { background: var(--accent); border-color: var(--accent); }
  .box:checked::after {
    content: ''; width: 4px; height: 9px; margin-top: -2px;
    border: solid var(--on-accent); border-width: 0 2px 2px 0; transform: rotate(45deg);
  }
  .bullet { width: 18px; text-align: center; color: var(--text-dim); flex: none; margin-right: 4px; }
  .text {
    flex: 1; min-width: 0; border: 0; background: none; font: inherit; color: var(--text);
    padding: 3px 6px; border-radius: 6px;
  }
  .text:focus { outline: none; background: var(--surface-2); }
  .done .text { color: var(--text-dim); text-decoration: line-through; }
  .chip {
    font-size: 0.72em; padding: 1px 7px; border-radius: 99px; flex: none;
    background: var(--surface-2); color: var(--text-dim); border: 1px solid var(--border);
  }
  .chip.p1 { color: var(--danger); border-color: var(--danger); }

  /* AI suggestions: dashed accent outline so they never look like the user's own values. */
  .suggest { display: inline-flex; align-items: center; gap: 2px; flex: none; }
  .tag {
    font-size: 0.72em; padding: 1px 8px; border-radius: 99px; cursor: help;
    border: 1px dashed var(--accent); color: var(--accent);
    background: color-mix(in srgb, var(--accent) 8%, transparent);
  }
  .suggest button {
    border: 0; background: none; cursor: pointer; border-radius: 6px; width: 22px; height: 22px;
    color: var(--text-dim); padding: 0;
  }
  .suggest .ok:hover { background: var(--accent); color: var(--on-accent); }
  .suggest .no:hover { background: var(--surface-2); color: var(--danger); }

  /* Quiet until the row is hovered or focused, so the list stays calm. */
  .tools { display: inline-flex; gap: 2px; flex: none; opacity: 0; transition: opacity 0.12s; }
  .row:hover .tools, .row:focus-within .tools { opacity: 1; }
  .ai {
    border: 0; background: none; cursor: pointer; border-radius: 6px; width: 24px; height: 24px;
    padding: 0; color: var(--text-dim);
  }
  .ai:hover:not(:disabled) { background: var(--surface-2); color: var(--accent); }
  .ai:disabled { opacity: 0.4; cursor: progress; }
</style>
