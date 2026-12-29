import { useState } from 'react'
import type { Entry, Line, Note, Section } from '../types'
import { followsText } from '../utils'

export interface Marks {
  notes: Record<string, Note>
  setNote: (id: string, text: string) => void
  setHidden: (id: string, hidden: boolean) => void
}

/** The reason box and the leave-out switch of one change. */
function MarkControls({ id, label, marks }: { id: string; label: string; marks: Marks }) {
  const saved = marks.notes[id]?.text ?? ''
  const hidden = marks.notes[id]?.hidden === true
  const [open, setOpen] = useState(false)
  const [text, setText] = useState(saved)
  if (hidden) {
    return <button className="link" onClick={() => marks.setHidden(id, false)}>Put back</button>
  }
  return (
    <div className="marks">
      {open || saved
        ? <textarea rows={2} value={text} autoFocus={open && !saved} aria-label={`Reason for ${label}`}
            placeholder="Why did you change this?" onChange={(e) => setText(e.target.value)}
            onBlur={() => { if (text !== saved) marks.setNote(id, text); setOpen(false) }} />
        : <button className="link" onClick={() => setOpen(true)}>Add reason</button>}
      <button className="link quiet" onClick={() => marks.setHidden(id, true)}>Leave out</button>
    </div>
  )
}

export function LineTable({ lines, marks }: { lines: (Line & { operations?: string[] })[]; marks: Marks }) {
  return (
    <table>
      <thead><tr><th>What</th><th>Before</th><th>After</th><th className="last">For the report</th></tr></thead>
      <tbody>
        {lines.map((line) => (
          <tr key={line.id} className={marks.notes[line.id]?.hidden ? 'left-out' : undefined}>
            <td>{line.label}
              {line.operations && <small>{line.operations.length} operations: {line.operations.join(', ')}</small>}
            </td>
            <td>{line.before}</td>
            <td><b>{line.after}</b></td>
            <td><MarkControls id={line.id} label={line.label} marks={marks} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function EntryBlock({ entry, marks }: { entry: Entry; marks: Marks }) {
  const hidden = marks.notes[entry.id]?.hidden === true
  return (
    <div className={hidden ? 'entry left-out' : 'entry'}>
      <div className="entry-head">
        <h3>{entry.title}</h3>
        {entry.kind !== 'changed' && <span className={`tag ${entry.kind}`}>{entry.kind === 'added' ? 'Added' : 'Removed'}</span>}
        <span className="muted">{entry.detail}</span>
        <MarkControls id={entry.id} label={entry.title} marks={marks} />
      </div>
      {!hidden && entry.changes.length > 0 && <LineTable lines={entry.changes} marks={marks} />}
      {!hidden && entry.follows.length > 0 && (
        <details>
          <summary>{entry.kind === 'added' ? 'Settings that are not Fusion’s defaults' : 'Changed as a result'} ({entry.follows.length})</summary>
          <p>{followsText(entry)}</p>
        </details>
      )}
    </div>
  )
}

export function SectionBlock({ section, marks }: { section: Section; marks: Marks }) {
  return (
    <section>
      <h2>{section.kind === 'setup' ? `Setup: ${section.title}` : section.title}</h2>
      {section.entries.map((entry) => <EntryBlock key={entry.id} entry={entry} marks={marks} />)}
    </section>
  )
}
