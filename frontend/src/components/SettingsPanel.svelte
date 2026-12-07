<script lang="ts">
  import { onMount } from 'svelte'
  import { api } from '../lib/api'
  import type { AIStatus, AuditEntry, Settings, TabRow } from '../lib/types'
  import { ApiError } from '../lib/api'

  interface Props {
    settings: Settings
    onSave: (next: Settings) => Promise<void>
    onClose: () => void
    onRestore: (id: string) => Promise<void>
    onAiChanged: (status: AIStatus) => void
  }
  let { settings, onSave, onClose, onRestore, onAiChanged }: Props = $props()

  // Edit a copy; every change is saved immediately so there is no "forgot to save" state.
  // svelte-ignore state_referenced_locally
  let draft = $state<Settings>($state.snapshot(settings) as Settings)
  let archived = $state<TabRow[]>([])
  let panel = $state<HTMLElement>()

  // ---- AI
  let status = $state<AIStatus | null>(null)
  let keyInput = $state('')
  let keyError = $state('')
  let keyBusy = $state(false)
  let consent = $state(false)
  let audit = $state<AuditEntry[]>([])
  let showAudit = $state(false)
  const MODELS = [
    ['claude-haiku-5-5', 'Haiku 5.5 (fastest, cheapest)'],
    ['claude-sonnet-5-5', 'Sonnet 5.5 (balanced)'],
    ['claude-opus-5-5', 'Opus 5.5 (most capable)'],
  ] as const

  async function loadAi() {
    try {
      status = await api.aiStatus()
      onAiChanged(status)
    } catch {
      status = null
    }
  }

  async function saveKey() {
    const value = keyInput
    keyError = ''
    keyBusy = true
    // Clear the field immediately: the key should not linger in the page once it is sent.
    keyInput = ''
    try {
      status = await api.setApiKey(value)
      onAiChanged(status)
    } catch (e) {
      keyError = e instanceof ApiError ? e.message : 'Could not save the key.'
    } finally {
      keyBusy = false
    }
  }

  async function removeKey() {
    try {
      status = await api.removeApiKey()
      onAiChanged(status)
      draft.ai.enabled = false
      await save()
    } catch (e) {
      keyError = e instanceof ApiError ? e.message : 'Could not remove the key.'
    }
  }

  async function toggleAi(on: boolean) {
    if (on && !consent) {
      draft.ai.enabled = false
      return
    }
    draft.ai.enabled = on
    await save()
    await loadAi()
  }

  async function toggleAudit() {
    showAudit = !showAudit
    if (showAudit) {
      try {
        audit = await api.aiAudit(30)
      } catch {
        audit = []
      }
    }
  }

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
    void loadAi()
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
    <h3>AI (optional)</h3>
    <p class="note">
      AI is off by default. When on, the text of <em>one item</em> is sent to Anthropic (Claude) only
      when you click ⚡ or ✨ on it. Nothing is sent in the background, and nothing is applied until
      you accept it.
    </p>

    <div class="field stack">
      Claude API key
      {#if status?.has_key}
        <div class="keyrow">
          <code>{status.key_hint}</code>
          <button onclick={removeKey}>Remove</button>
        </div>
        <span class="note">Stored encrypted on this computer. It is never shown again.</span>
      {:else}
        <form
          class="keyrow"
          onsubmit={(e) => {
            e.preventDefault()
            if (keyInput.trim()) void saveKey()
          }}
        >
          <input
            type="password"
            bind:value={keyInput}
            placeholder="sk-ant-…"
            autocomplete="off"
            spellcheck="false"
            aria-label="Claude API key"
          />
          <button type="submit" disabled={keyBusy || !keyInput.trim()}>Save</button>
        </form>
        <span class="note">
          Get one at console.anthropic.com. It is stored encrypted and is never sent anywhere but Anthropic.
        </span>
      {/if}
      {#if keyError}<span class="error" role="alert">{keyError}</span>{/if}
    </div>

    {#if status?.has_key}
      {#if !draft.ai.enabled}
        <label class="check consent">
          <input type="checkbox" bind:checked={consent} />
          <span>
            I understand that the text of items I choose will be sent to Anthropic, and that
            Anthropic's terms and privacy policy apply to it.
          </span>
        </label>
      {/if}
      <label class="check">
        <input
          type="checkbox"
          checked={draft.ai.enabled}
          disabled={!draft.ai.enabled && !consent}
          onchange={(e) => toggleAi(e.currentTarget.checked)}
        />
        Enable AI features
      </label>
    {:else}
      <p class="note">Add a key to turn AI on.</p>
    {/if}

    {#if draft.ai.enabled}
      <label class="check">
        <input type="checkbox" bind:checked={draft.ai.features.effort_and_priority} onchange={save} />
        Estimate priority and effort (⚡)
      </label>
      <label class="check">
        <input type="checkbox" bind:checked={draft.ai.features.plans} onchange={save} />
        Break tasks into steps (✨)
      </label>
      <label>
        Estimates use
        <select bind:value={draft.ai.fast_model} onchange={save}>
          {#each MODELS as [id, label] (id)}<option value={id}>{label}</option>{/each}
        </select>
      </label>
      <label>
        Plans use
        <select bind:value={draft.ai.plan_model} onchange={save}>
          {#each MODELS as [id, label] (id)}<option value={id}>{label}</option>{/each}
        </select>
      </label>
      <label>
        Hide suggestions below {Math.round(draft.ai.min_confidence * 100)}% confidence
        <input type="range" min="0" max="1" step="0.05" bind:value={draft.ai.min_confidence} onchange={save} />
      </label>
      <label>
        Monthly limit: ${draft.ai.monthly_cap_usd.toFixed(2)}
        <input type="range" min="0" max="50" step="0.5" bind:value={draft.ai.monthly_cap_usd} onchange={save} />
      </label>
      {#if status}
        <p class="note">
          This month: ${status.month_spend_usd.toFixed(3)} of ${status.monthly_cap_usd.toFixed(2)}
          · {status.tokens_this_month.calls} requests ·
          {(status.tokens_this_month.input + status.tokens_this_month.output).toLocaleString()} tokens.
          Costs are estimates from published prices, and are an upper bound while a request is running.
        </p>
      {/if}
      <p class="note">Tip: open a tab's ⋯ menu and choose "Never send to AI" to keep a whole tab private.</p>
      <button class="link" onclick={toggleAudit}>{showAudit ? 'Hide' : 'Show'} what was sent</button>
      {#if showAudit}
        {#if audit.length === 0}
          <p class="note">No requests yet.</p>
        {:else}
          <table class="audit">
            <thead><tr><th>When</th><th>What</th><th>Model</th><th>Cost</th><th>You</th></tr></thead>
            <tbody>
              {#each audit as a (a.id)}
                <tr>
                  <td>{new Date(a.ts).toLocaleString()}</td>
                  <td>{a.feature}</td>
                  <td>{a.model.replace('claude-', '')}</td>
                  <td>${a.cost_usd.toFixed(4)}</td>
                  <td>{a.decision ?? ''}{a.note ? ` (${a.note})` : ''}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        {/if}
      {/if}
    {/if}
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
  .stack { flex-direction: column; align-items: stretch; gap: 6px; }
  .keyrow { display: flex; gap: 8px; align-items: center; }
  .keyrow input {
    flex: 1; min-width: 0; font: inherit; padding: 6px 8px; border-radius: 6px;
    border: 1px solid var(--border); background: var(--surface); color: var(--text);
  }
  .keyrow code { flex: 1; padding: 6px 8px; background: var(--surface-2); border-radius: 6px; }
  .keyrow button, .link {
    font: inherit; padding: 5px 12px; border-radius: 6px; cursor: pointer;
    border: 1px solid var(--border); background: var(--surface-2); color: var(--text);
  }
  .keyrow button:disabled { opacity: 0.5; cursor: default; }
  .link { border: 0; background: none; color: var(--accent); padding: 4px 0; }
  .error { color: var(--danger); font-size: 0.85em; }
  .consent { align-items: flex-start; font-size: 0.9em; }
  .audit { width: 100%; border-collapse: collapse; font-size: 0.78em; margin-top: 6px; }
  .audit th, .audit td { text-align: left; padding: 3px 6px 3px 0; border-bottom: 1px solid var(--border); }
  .audit th { color: var(--text-dim); font-weight: 500; }
  .check { justify-content: flex-start; }
  .archived { list-style: none; padding: 0; margin: 0; }
  .archived li { display: flex; justify-content: space-between; align-items: center; padding: 4px 0; }
  .archived button {
    font: inherit; padding: 3px 10px; border-radius: 6px; cursor: pointer;
    border: 1px solid var(--border); background: var(--surface-2);
  }
</style>
