import { describe, expect, it } from 'vitest'
import type { Entry, ProgramFile, Version } from './types'
import { firstChoice, followsText, hiddenCount, isAppState, fileLabel } from './utils'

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

describe('followsText', () => {
  const entry = (kind: Entry['kind']): Entry => ({
    id: 'e', title: '', kind, detail: '', changes: [],
    follows: [{ id: 'a', label: 'Stepover', before: '0.1 in', after: '0.2 in' }],
  })
  it('shows both values for a changed operation', () => {
    expect(followsText(entry('changed'))).toBe('Stepover: 0.1 in → 0.2 in')
  })
  it('shows only the setting for an added one', () => {
    expect(followsText(entry('added'))).toBe('Stepover: 0.2 in')
  })
})

describe('hiddenCount', () => {
  it('does not count changes that only have a note', () => {
    expect(hiddenCount({ a: { hidden: true }, b: { text: 'why' } })).toBe(1)
  })
})

describe('isAppState', () => {
  it('rejects the error answer', () => {
    expect(isAppState({ error: 'Internal error' })).toBe(false)
  })
})
