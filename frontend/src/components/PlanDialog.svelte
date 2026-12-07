<script lang="ts">
  import { onMount } from 'svelte'
  import type { PlanProposal } from '../lib/types'

  interface Props {
    plan: PlanProposal
    working: boolean
    onApply: (chosen: number[]) => void
    onCancel: () => void
  }
  let { plan, working, onApply, onCancel }: Props = $props()

  // Every step starts selected: the common case is "yes, all of it".
  let picked = $state<boolean[]>([])
  let dialog = $state<HTMLElement>()

  onMount(() => {
    picked = plan.steps.map(() => true)
    dialog?.focus()
  })

  const chosen = $derived(picked.flatMap((on, i) => (on ? [i] : [])))

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') onCancel()
    else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && chosen.length > 0 && !working) {
      e.preventDefault()
      onApply(chosen)
    }
  }
</script>

<svelte:window onkeydown={onKey} />

<div class="scrim" role="presentation" onclick={onCancel}></div>
<div class="dialog" role="dialog" aria-modal="true" aria-label="Suggested steps" tabindex="-1" bind:this={dialog}>
  <h2>Suggested steps</h2>
  <p class="source">For: <strong>{plan.source_text}</strong></p>
  <p class="note">Nothing is added until you choose. Uncheck any step you do not want.</p>

  <ul>
    {#each plan.steps as step, i (i)}
      <li>
        <label>
          <input type="checkbox" bind:checked={picked[i]} />
          <span>{step}</span>
        </label>
      </li>
    {/each}
  </ul>

  <footer>
    <button class="plain" onclick={onCancel}>Cancel</button>
    <button class="primary" disabled={chosen.length === 0 || working} onclick={() => onApply(chosen)}>
      {working ? 'Adding…' : `Add ${chosen.length} step${chosen.length === 1 ? '' : 's'}`}
    </button>
  </footer>
</div>

<style>
  .scrim { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.4); z-index: 40; }
  .dialog {
    position: fixed; z-index: 41; top: 12vh; left: 50%; transform: translateX(-50%);
    width: min(520px, calc(100vw - 32px)); max-height: 76vh; overflow-y: auto;
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    box-shadow: var(--shadow); padding: 20px 22px;
  }
  .dialog:focus { outline: none; }
  h2 { margin: 0 0 6px; font-size: 1.15em; }
  .source { margin: 0 0 4px; color: var(--text-dim); overflow-wrap: anywhere; }
  .source strong { color: var(--text); font-weight: 600; }
  .note { margin: 0 0 12px; color: var(--text-dim); font-size: 0.85em; }
  ul { list-style: none; margin: 0; padding: 0; }
  li label { display: flex; gap: 10px; align-items: flex-start; padding: 7px 4px; border-radius: 6px; cursor: pointer; }
  li label:hover { background: var(--surface-2); }
  input[type='checkbox'] { accent-color: var(--accent); margin-top: 3px; flex: none; }
  /* Rendered as text only, never as markup. */
  li span { overflow-wrap: anywhere; }
  footer { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
  button { font: inherit; padding: 7px 16px; border-radius: 6px; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); }
  button.primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
  button:disabled { opacity: 0.5; cursor: default; }
</style>
