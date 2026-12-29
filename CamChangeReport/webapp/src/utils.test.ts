import { describe, expect, it } from 'vitest'
import type { ProgramFile, Version } from './types'
import { firstChoice, hiddenCount, isAppState, fileLabel, otherSetups, saversTell, sidesText, stepText } from './utils'

const version = (n: number, extra: Partial<Version> = {}): Version => ({
  version: n, saved_by: 'A', saved_on: '', comment: '', suggested: false, ...extra,
})

describe('firstChoice', () => {
  it('starts on the suggested version, not the newest', () => {
    expect(firstChoice([version(6), version(3, { suggested: true })])).toBe(3)
  })
  it('falls back to the newest earlier version', () => {
    expect(firstChoice([version(6), version(5)])).toBe(6)
  })
  it('has nothing to choose in a file with one version', () => {
    expect(firstChoice([])).toBeNull()
  })
})

describe('fileLabel', () => {
  const file = (extra: Partial<ProgramFile>): ProgramFile => ({
    id: 'f', name: 'Job', label: 'Your version', saved_by: '', saved_on: '', unsaved: false, ...extra,
  })
  it('says when unsaved edits are included', () => {
    expect(fileLabel(file({ saved_by: 'A', saved_on: 'Jan 31', unsaved: true })))
      .toBe('Your version, saved by A, Jan 31, plus unsaved edits')
  })
  it('leaves out what is not known', () => {
    expect(fileLabel(file({}))).toBe('Your version')
  })
})

describe('stepText', () => {
  it('counts a step only when it is done more than once', () => {
    const step = { method: 'Contour', tool: '3/16 in bull', figures: '', times: 1, sides: ['+Y'], paths: [] }
    expect(stepText(step)).toBe('Contour, 3/16 in bull')
    expect(stepText({ ...step, times: 2 })).toBe('2 × Contour, 3/16 in bull')
  })
})

describe('hiddenCount', () => {
  it('does not count changes that only have a note', () => {
    expect(hiddenCount([{ id: 'a' }, { id: 'b' }], { a: { hidden: true }, b: { text: 'why' }, gone: { hidden: true } })).toBe(1)
  })
})

describe('sidesText', () => {
  it('names each side once', () => {
    const step = (...sides: string[]) => ({ method: 'Contour', tool: '', figures: '', times: 1, sides, paths: [] })
    expect(sidesText([step('+Y'), step('+Y', '−Y')])).toBe('from +Y and −Y')
    expect(sidesText([step()])).toBe('')
  })
})

describe('otherSetups', () => {
  it('names a setup only when it is not the first one', () => {
    const step = (setup: string) => ({ method: 'Contour', tool: '', figures: '', times: 1, sides: [], paths: [{ setup }] })
    const steps = [step('Setup1'), step('Setup1'), step('Setup2')]
    expect(steps.map((s) => otherSetups(s, steps))).toEqual(['', '', 'Setup2'])
  })
})

describe('saversTell', () => {
  it('is false when Fusion names one person for every save', () => {
    expect(saversTell([version(2), version(1)])).toBe(false)
    expect(saversTell([version(2), version(1, { saved_by: 'B' })])).toBe(true)
  })
})

describe('isAppState', () => {
  it('rejects the error answer', () => {
    expect(isAppState({ error: 'Internal error' })).toBe(false)
  })
})
