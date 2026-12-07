<script lang="ts">
  import { onMount } from 'svelte'
  import { api } from '../lib/api'
  import type { Settings, TabRow } from '../lib/types'

  interface Props {
    settings: Settings
    onSave: (next: Settings) => Promise<void>
    onClose: () => void
    onRestore: (id: string) => Promise<void>
  }
  let { settings, onSave, onClose, onRestore }: Props = $props()

  // Edit a copy; every change is saved immediately so there is no "forgot to save" state.
  // svelte-ignore state_referenced_locally
  let draft = $state<Settings>($state.snapshot(settings) as Settings)
  let archived = $state<TabRow[]>([])
  let panel = $state<HTMLElement>()

  const ACCENTS = ['#4f6bed', '#0091ff', '#30a46c', '#e5a000', '#f76b15', '#e5484d', '#8e4ec6']

  async function save() {
    await onSave($state.snapshot(draft) as Settings)
  }

  async function loadArchived() {
    try {
      archived = await api.listArchived()
    } catch {
      archived = []
    }
  }

  async function restore(id: string) {
    await onRestore(id)
    await loadArchived()
  }

  onMount(() => {
    void loadArchived()
    panel?.focus()
  })

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') onClose()
  }
</script>

<svelte:window onkeydown={onKey} />

<div class="scrim" role="presentation" onclick={onClose}></div>
<div class="panel" role="dialog" aria-modal="true" aria-label="Settings" tabindex="-1" bind:this={panel}>
  <header>
    <h2>Settings</h2>
    <button class="close" aria-label="Close settings" onclick={onClose}>✕</button>
  </header>

  <section>
    <h3>Appearance</h3>
    <label>
      Theme
      <select bind:value={draft.appearance.theme} onchange={save}>
        <option value="system">Match system</option>
        <option value="light">Light</option>
        <option value="dark">Dark</option>
      </select>
    </label>
    <div class="field">
      Accent colour
      <div class="swatches">
        {#each ACCENTS as c}
          <button
            class="swatch"
            style:--c={c}
            aria-label={`Accent ${c}`}
            aria-pressed={draft.appearance.accent === c}
            onclick={() => {
              draft.appearance.accent = c
              void save()
            }}
          ></button>
        {/each}
      </div>
    </div>
    <label>
      Density
      <select bind:value={draft.appearance.density} onchange={save}>
        <option value="compact">Compact</option>
        <option value="comfortable">Comfortable</option>
        <option value="spacious">Spacious</option>
      </select>
    </label>
    <label>
      Font
      <select bind:value={draft.appearance.font_family} onchange={save}>
        <option value="system">System</option>
        <option value="serif">Serif</option>
        <option value="mono">Monospace</option>
      </select>
    </label>
    <label>
      Text size: {draft.appearance.font_size_px}px
      <input type="range" min="10" max="28" bind:value={draft.appearance.font_size_px} onchange={save} />
    </label>
  </section>

  <section>
    <h3>Keyboard</h3>
    <ul class="keys">
      <li><kbd>Enter</kbd> new item</li>
      <li><kbd>Tab</kbd> / <kbd>Shift+Tab</kbd> nest / un-nest</li>
      <li><kbd>Ctrl+Enter</kbd> complete</li>
      <li><kbd>Shift+Enter</kbd> new nested item</li>
      <li><kbd>Alt+↑</kbd> / <kbd>Alt+↓</kbd> move item</li>
      <li><kbd>Ctrl+.</kbd> collapse or expand</li>
      <li><kbd>Ctrl+Shift+B</kbd> checkbox ⇄ bullet</li>
      <li><kbd>Ctrl+Z</kbd> / <kbd>Ctrl+Shift+Z</kbd> undo / redo</li>
      <li><kbd>Ctrl+1…9</kbd> jump to tab</li>
    </ul>
    <p class="note">Remapping keys comes later.</p>
  </section>

  <section>
    <h3>AI</h3>
    <p class="note">
      AI is off and nothing leaves this computer. AI features arrive in a later version; the
      settings for them are saved now.
    </p>
    <label class="check">
      <input type="checkbox" bind:checked={draft.ai.enabled} onchange={save} disabled />
      Enable AI (not available yet)
    </label>
  </section>

  <section>
    <h3>Archived tabs</h3>
    {#if archived.length === 0}
      <p class="note">None.</p>
    {:else}
      <ul class="archived">
        {#each archived as t (t.id)}
          <li>
            <span>{t.name}</span>
            <button onclick={() => restore(t.id)}>Restore</button>
          </li>
        {/each}
      </ul>
    {/if}
  </section>
</div>

<style>
  .scrim { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.35); z-index: 30; }
  .panel {
    position: fixed; top: 0; right: 0; bottom: 0; width: min(380px, 100vw); z-index: 31;
    background: var(--surface); border-left: 1px solid var(--border); box-shadow: var(--shadow);
    padding: 16px 20px; overflow-y: auto;
  }
  .panel:focus { outline: none; }
  header { display: flex; justify-content: space-between; align-items: center; }
  h2 { margin: 0; font-size: 1.2em; }
  h3 { font-size: 0.8em; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-dim); margin: 24px 0 8px; }
  .close { border: 0; background: none; cursor: pointer; color: var(--text-dim); border-radius: 6px; width: 30px; height: 30px; }
  .close:hover { background: var(--surface-2); }
  label, .field { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 7px 0; }
  select {
    font: inherit; padding: 4px 8px; border-radius: 6px; border: 1px solid var(--border);
    background: var(--surface); color: var(--text);
  }
  input[type='range'] { width: 150px; accent-color: var(--accent); }
  .swatches { display: flex; gap: 8px; }
  .swatch {
    width: 22px; height: 22px; border-radius: 50%; border: 2px solid transparent;
    background: var(--c); cursor: pointer; padding: 0;
  }
  .swatch[aria-pressed='true'] { border-color: var(--text); }
  .keys { list-style: none; padding: 0; margin: 0; line-height: 2; font-size: 0.9em; }
  kbd {
    background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px;
    padding: 0 5px; font-family: ui-monospace, Consolas, monospace; font-size: 0.9em;
  }
  .note { color: var(--text-dim); font-size: 0.85em; margin: 6px 0; }
  .check { justify-content: flex-start; }
  .archived { list-style: none; padding: 0; margin: 0; }
  .archived li { display: flex; justify-content: space-between; align-items: center; padding: 4px 0; }
  .archived button {
    font: inherit; padding: 3px 10px; border-radius: 6px; cursor: pointer;
    border: 1px solid var(--border); background: var(--surface-2);
  }
</style>
