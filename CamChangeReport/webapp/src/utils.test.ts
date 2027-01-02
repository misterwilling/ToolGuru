import { describe, expect, it } from 'vitest'
import type { ProgramFile } from './types'
import { hiddenCount, isAppState, fileLabel, otherSetups, sidesText, stepText } from './utils'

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

describe('isAppState', () => {
  it('rejects the error answer', () => {
    expect(isAppState({ error: 'Internal error' })).toBe(false)
  })
})
