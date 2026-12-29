import { useEffect, useState } from 'react'
import type { Area, AppState, Note, Step } from '../types'
import { otherSetups, shotId, sidesText, stepText } from '../utils'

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

type Shown = Pick<AppState, 'pictures' | 'rings' | 'cut'>

function Side({ area, side, shown }: { area: Area; side: 'before' | 'now'; shown: Shown }) {
  const steps: Step[] = area[side]
  return (
    <div className={side}>
      <small className="side-label"><b>{side === 'now' ? 'Now' : 'Before'}</b> {sidesText(steps)}</small>
      {steps.length === 0 && <div className="muted">{side === 'now' ? 'No operation cuts this now' : 'No separate step before'}</div>}
      <div className="steps">
        {steps.map((step, i) => {
          const id = shotId(area.id, side, i)
          const picture = shown.pictures[id]
          const setup = side === 'now' ? otherSetups(step, steps) : ''
          return (
            <div key={i} className="step">
              {picture && (
                <div className="picture">
                  <img src={picture} alt="" />
                  {shown.rings[id] && (
                    <svg viewBox="0 0 400 300">
                      {shown.rings[id].map(([x, y, r]) => (
                        <circle key={`${x} ${y}`} cx={x * 400} cy={y * 300} r={Math.max(r * 300 + 11, 20)} />
                      ))}
                    </svg>
                  )}
                </div>
              )}
              {i + 1}. {stepText(step)}<small>{step.figures}{setup && ` · in ${setup}`}</small>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function AreaBlock({ area, marks, shown }: {
  area: Area; marks: Marks; shown: Shown
}) {
  const hidden = marks.notes[area.id]?.hidden === true
  const tag = area.switched ? `Switched ${area.switched}` : TAGS[area.status]
  return (
    <div className={hidden ? `entry ${area.group} left-out` : `entry ${area.group}`}>
      <div className="entry-head">
        <h3>{area.title}</h3>
        {tag && <span className={`tag ${area.status}`}>{tag}</span>}
        {shown.cut.includes(area.id) && <span className="muted">shown cut open</span>}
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
            <Side area={area} side="before" shown={shown} />
            <Side area={area} side="now" shown={shown} />
          </div>
          {area.also.length > 0 && <p className="muted">Also: {area.also.join('; ')}</p>}
          <p className="muted">In Fusion: {area.names.join(', ')}</p>
        </>
      )}
    </div>
  )
}
