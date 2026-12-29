import type { AppState, Entry, Note, ProgramFile, Version } from './types'

export function isAppState(value: unknown): value is AppState {
  return typeof value === 'object' && value !== null
    && 'versions' in value && 'notes' in value
}

/** The numbered version to start on: the one Python thinks is the
 *  programmer's last, else the newest. */
export function firstChoice(versions: Version[]): number | null {
  const pick = versions.find((v) => v.suggested) ?? versions[0]
  return pick ? pick.version : null
}

/** "Older version, saved by A, Jan 31, 2026, 2:05:09 AM" */
export function fileLabel(file: ProgramFile): string {
  const saved = [file.saved_by && `saved by ${file.saved_by}`, file.saved_on]
  return [file.label, ...saved].filter(Boolean).join(', ') + (file.unsaved ? ', plus unsaved edits' : '')
}

/** "Changed as a result" on one line. */
export function followsText(entry: Entry): string {
  return entry.follows
    .map((f) => (entry.kind === 'added' ? `${f.label}: ${f.after}` : `${f.label}: ${f.before} → ${f.after}`))
    .join('; ')
}

export function hiddenCount(notes: Record<string, Note>): number {
  return Object.values(notes).filter((n) => n.hidden).length
}
