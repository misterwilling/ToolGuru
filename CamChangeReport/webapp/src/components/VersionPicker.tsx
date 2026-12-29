import { useEffect, useState } from 'react'
import type { AppState } from '../types'
import { fileLabel, firstChoice } from '../utils'

interface Props {
  state: AppState
  busy: boolean
  run: (action: string, data?: unknown) => void
}

type Way = 'open' | 'time' | 'version'

export function VersionPicker({ state, busy, run }: Props) {
  const { job, versions, olderOpen } = state
  const [way, setWay] = useState<Way>('time')
  const [time, setTime] = useState('')
  const [who, setWho] = useState('')
  const [chosen, setChosen] = useState<number | null>(null)

  // An older one that is already open is the surest choice.
  useEffect(() => setWay(olderOpen > 0 ? 'open' : 'time'), [job?.id, olderOpen])
  useEffect(() => setChosen(firstChoice(versions)), [job?.id, versions.length])

  if (!job) {
    return <button onClick={() => run('get_state')} disabled={busy}>Check again</button>
  }

  const ready = way === 'open' ? olderOpen > 0 : way === 'time' ? time !== '' : chosen !== null
  const compare = () => run('compare', way === 'version'
    ? { kind: way, version: chosen }
    : { kind: way, time, who: who.trim() })
  const choice = (value: Way, label: string, disabled = false) => (
    <label className="way">
      <input type="radio" name="way" checked={way === value} disabled={busy || disabled}
        onChange={() => setWay(value)} />
      <b>{label}</b>
    </label>
  )
  const details = (
    <div className="fields">
      <label>Date and time in History
        <input type="datetime-local" step={1} value={time} disabled={busy}
          onChange={(e) => setTime(e.target.value)} />
      </label>
      <label>Programmer (optional)
        <input type="text" value={who} disabled={busy} onChange={(e) => setWho(e.target.value)} />
      </label>
    </div>
  )

  return (
    <>
      <p><b>{job.name}</b> <span className="muted">{fileLabel(job)}</span></p>
      <h2>What should it be compared with?</h2>
      <div className="ways">
        <div>
          {choice('open', 'The older version I have open', olderOpen === 0)}
          <p className="muted">{olderOpen > 0
            ? 'An older version of this program is open. Its date and name are only used as labels in the report.'
            : 'Open it from Fusion’s History with More, then Open. Then press Refresh.'}</p>
          {way === 'open' && olderOpen > 0 && details}
        </div>
        <div>
          {choice('time', 'The program as it was at a date and time')}
          <p className="muted">Copy the time of the programmer’s last save from Fusion’s History.</p>
          {way === 'time' && details}
        </div>
        {versions.length > 0 && (
          <div>
            {choice('version', 'A numbered version')}
            {way === 'version' && (
              <div className="versions">
                {versions.map((v) => (
                  <label key={v.version} className={v.version === chosen ? 'chosen' : undefined}>
                    <input type="radio" name="version" disabled={busy}
                      checked={v.version === chosen} onChange={() => setChosen(v.version)} />
                    <b>{v.saved_on}</b>
                    <span>{v.saved_by}</span>
                    <span className="muted">Version {v.version}{v.comment && `, ${v.comment}`}</span>
                    {v.suggested && <span className="tag">Last saved by someone else</span>}
                  </label>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
      <div className="actions">
        <button className="primary" disabled={busy || !ready} onClick={compare}>Compare</button>
        <button disabled={busy} onClick={() => run('get_state')}>Refresh</button>
      </div>
      <p className="muted">Nothing is saved or changed in either version. Leave Fusion alone
        while it compares, because it switches between the two to take pictures.</p>
    </>
  )
}
