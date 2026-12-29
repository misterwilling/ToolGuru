import type { AppState, Note, ProgramFile, Step, Version } from './types'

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

/** "2 × Contour, 3/16 in bull" */
export function stepText(step: Step): string {
  return `${step.times > 1 ? `${step.times} × ` : ''}${step.method}, ${step.tool}`
}

/** The same as `shot_id` in views.py. */
export function shotId(areaId: string, side: 'before' | 'now', step: number): string {
  return `${areaId}|${side}|${step}`
}

/** "from +Y and −Y" */
export function sidesText(steps: Step[]): string {
  const sides = [...new Set(steps.flatMap((s) => s.sides))]
  return sides.length > 0 ? `from ${sides.join(' and ')}` : ''
}

/** The setups of a step that is not in the same one as the first step. */
export function otherSetups(step: Step, steps: Step[]): string {
  const first = steps[0]?.paths[0]?.setup
  return [...new Set(step.paths.map((p) => p.setup))].filter((s) => s !== first).join(', ')
}

/** A mark can be left from an area that is no longer there. */
export function hiddenCount(areas: { id: string }[], notes: Record<string, Note>): number {
  return areas.filter((a) => notes[a.id]?.hidden).length
}

/** Fusion often names the same person for every save, which then says nothing. */
export function saversTell(versions: Version[]): boolean {
  return new Set(versions.map((v) => v.saved_by)).size > 1
}
