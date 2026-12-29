import { useState } from 'react'
import type { Area, Note, Step } from '../types'
import { stepText } from '../utils'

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
        ? <textarea rows={2} maxLength={200} value={text} autoFocus={open && !saved} aria-label={`Reason for ${label}`}
            placeholder="Why did you change this?" onChange={(e) => setText(e.target.value)}
            onBlur={() => { if (text !== saved) marks.setNote(id, text); setOpen(false) }} />
        : <button className="link" onClick={() => setOpen(true)}>Add reason</button>}
      <button className="link quiet" onClick={() => marks.setHidden(id, true)}>Leave out</button>
    </div>
  )
}

/** One note about the whole job, printed at the top of the report. */
export function GeneralNote({ marks }: { marks: Marks }) {
  const saved = marks.notes.general?.text ?? ''
  const [text, setText] = useState(saved)
  return (
    <label className="general">What the programmer should do from now on (optional, goes on page 1)
      <textarea rows={2} maxLength={400} value={text} onChange={(e) => setText(e.target.value)}
        onBlur={() => { if (text !== saved) marks.setNote('general', text) }} />
    </label>
  )
}

const TAGS = { new: 'New', replaced: 'Replaced', changed: 'Edited', gone: 'Gone' }

function Steps({ steps, empty }: { steps: Step[]; empty: string }) {
  if (steps.length === 0) return <span className="muted">{empty}</span>
  return <>{steps.map((step, i) => <div key={i} className="step">{stepText(step)}<small>{step.figures}</small></div>)}</>
}

export function AreaBlock({ area, marks }: { area: Area; marks: Marks }) {
  const hidden = marks.notes[area.id]?.hidden === true
  return (
    <div className={hidden ? 'entry left-out' : 'entry'}>
      <div className="entry-head">
        <h3>{area.title}</h3>
        <span className={`tag ${area.status}`}>{TAGS[area.status]}</span>
        {!area.sure && <span className="muted">likely</span>}
        <MarkControls id={area.id} label={area.title} marks={marks} />
      </div>
      {!hidden && (
        <>
          <div className="sides">
            <div><small className="muted">Before</small><Steps steps={area.before} empty="Not there before" /></div>
            <div><small className="muted">Now</small><Steps steps={area.now} empty="No operation found" /></div>
          </div>
          {area.also.length > 0 && <p className="muted">Also: {area.also.join('; ')}</p>}
          <p className="muted">In Fusion: {area.names.join(', ')}</p>
        </>
      )}
    </div>
  )
}
