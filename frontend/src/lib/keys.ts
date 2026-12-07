/** Match a KeyboardEvent against a chord string such as "Ctrl+Shift+Tab" or "Enter". */
export function matches(e: KeyboardEvent, chord: string | undefined): boolean {
  if (!chord) return false
  const parts = chord.split('+')
  const key = parts.pop() as string
  const want = {
    ctrl: parts.includes('Ctrl'),
    alt: parts.includes('Alt'),
    shift: parts.includes('Shift'),
    meta: parts.includes('Meta'),
  }
  if (e.ctrlKey !== want.ctrl || e.altKey !== want.alt) return false
  if (e.shiftKey !== want.shift || e.metaKey !== want.meta) return false
  return e.key.toLowerCase() === key.toLowerCase()
}
