import { useEffect, useState } from 'react'
import type { Area, Note, Step } from '../types'
import { shotId, sidesText, stepText } from '../utils'

export interface Marks {
  notes: Record<string, Note>
  setNote: (id: string, text: string) => void
  setHidden: (id: string, hidden: boolean) => void
}

/** A text box that saves itself after a pause and when it is left. */
function NoteBox({ id, marks, max, label, placeholder }: {
  id: string; marks: Marks; max: number; label: string; placeholder: string
}) {
  const saved = marks.notes[id]?.text ?? ''
  const [text, setText] = useState(saved)
  const [typed, setTyped] = useState(false)
  const changed = text.trim() !== saved
  const save = () => { if (changed) marks.setNote(id, text) }
  useEffect(() => {
    if (!changed) return
    const timer = setTimeout(save, 800)
    return () => clearTimeout(timer)
  }, [text])
  return (
    <div className="note">
      <textarea rows={2} maxLength={max} value={text} aria-label={label} placeholder={placeholder}
        onChange={(e) => { setText(e.target.value); setTyped(true) }} onBlur={save} />
      {typed && <small className="muted">{changed ? 'Saving…' : 'Saved'}</small>}
    </div>
  )
}

/** One note about the whole job, printed at the top of the report. */
export function GeneralNote({ marks }: { marks: Marks }) {
  return (
    <div className="general">What the programmer should do from now on (optional, goes on page 1)
      <NoteBox id="general" marks={marks} max={400} label="Note about the whole job" placeholder="" />
    </div>
  )
}

const TAGS = { new: 'New', replaced: '', changed: 'Edited', gone: 'Gone' }

function Side({ area, side, pictures }: { area: Area; side: 'before' | 'now'; pictures: Record<string, string> }) {
  const steps: Step[] = area[side]
  return (
    <div className={side}>
      <small className="side-label"><b>{side === 'now' ? 'Now' : 'Before'}</b> {sidesText(steps)}</small>
      {steps.length === 0 && <div className="muted">{side === 'now' ? 'No operation cuts this now' : 'Not cut before'}</div>}
      <div className="steps">
        {steps.map((step, i) => {
          const picture = pictures[shotId(area.id, side, i)]
          return (
            <div key={i} className="step">
              {picture && <img src={picture} alt="" />}
              {i + 1}. {stepText(step)}<small>{step.figures}</small>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function AreaBlock({ area, marks, pictures }: {
  area: Area; marks: Marks; pictures: Record<string, string>
}) {
  const hidden = marks.notes[area.id]?.hidden === true
  const tag = area.switched ? `Switched ${area.switched}` : TAGS[area.status]
  return (
    <div className={hidden ? `entry ${area.group} left-out` : `entry ${area.group}`}>
      <div className="entry-head">
        <h3>{area.title}</h3>
        {tag && <span className={`tag ${area.status}`}>{tag}</span>}
        {!area.sure && <span className="muted">likely match</span>}
        <button className="link quiet" onClick={() => marks.setHidden(area.id, !hidden)}>
          {hidden ? 'Put back' : 'Leave out'}
        </button>
      </div>
      {!hidden && (
        <>
          <NoteBox id={area.id} marks={marks} max={200} label={`Reason for ${area.title}`}
            placeholder="Why did you change this? (optional)" />
          <div className="sides">
            <Side area={area} side="before" pictures={pictures} />
            <Side area={area} side="now" pictures={pictures} />
          </div>
          {area.also.length > 0 && <p className="muted">Also: {area.also.join('; ')}</p>}
          <p className="muted">In Fusion: {area.names.join(', ')}</p>
        </>
      )}
    </div>
  )
}
