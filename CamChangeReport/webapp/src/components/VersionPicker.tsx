import { useEffect, useState } from 'react'
import type { AppState } from '../types'
import { fileLabel } from '../utils'

interface Props {
  state: AppState
  run: (action: string, data?: unknown) => void
  time: string
  setTime: (time: string) => void
  who: string
  setWho: (who: string) => void
  chosen: number | null
  setChosen: (version: number | null) => void
}

type Way = 'open' | 'time' | 'version'

export function VersionPicker({ state, run, time, setTime, who, setWho, chosen, setChosen }: Props) {
  const { job, versions, olderOpen } = state
  const [way, setWay] = useState<Way>('time')

  // An older one that is already open is the surest choice, then the list: no typing.
  const listed = versions.length > 0
  useEffect(() => setWay(olderOpen > 0 ? 'open' : listed ? 'version' : 'time'), [job?.id, olderOpen, listed])

  if (!job) {
    return <button onClick={() => run('get_state')}>Check again</button>
  }

  const ready = way === 'open' ? olderOpen > 0 : way === 'time' ? time !== '' : versions.some((v) => v.version === chosen)
  const compare = () => run('compare', way === 'version'
    ? { kind: way, version: chosen, who: who.trim() }
    : { kind: way, time, who: who.trim() })
  const choice = (value: Way, label: string, disabled = false) => (
    <label className="way">
      <input type="radio" name="way" checked={way === value} disabled={disabled}
        onChange={() => setWay(value)} />
      <b>{label}</b>
    </label>
  )
  const programmer = (
    <label>Programmer’s name, for the report (optional)
      <input type="text" value={who} onChange={(e) => setWho(e.target.value)} />
    </label>
  )
  const details = (
    <div className="fields">
      <label>Date and time in History
        <input type="datetime-local" step={1} value={time} onChange={(e) => setTime(e.target.value)} />
      </label>
      {programmer}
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
        {listed && (
          <div>
            {choice('version', 'A saved version from this list')}
            <p className="muted">Find the programmer’s last save in Fusion’s History, under “Changed by”,
              and pick the one with the same date and time here (a second or two off is normal). Fusion does not tell
              add-ins who made each save.</p>
            {way === 'version' && (
              <>
                <div className="versions">
                  {versions.map((v) => (
                    <label key={v.version} className={v.version === chosen ? 'chosen' : undefined}>
                      <input type="radio" name="version"
                        checked={v.version === chosen} onChange={() => setChosen(v.version)} />
                      <b>{v.saved_on}</b>
                      <span className="muted">Version {v.version}{v.comment && `, ${v.comment}`}</span>
                    </label>
                  ))}
                </div>
                <div className="fields">{programmer}</div>
              </>
            )}
          </div>
        )}
        <div>
          {choice('time', 'The program as it was at a date and time')}
          <p className="muted">Copy the time of the programmer’s last save from Fusion’s History.</p>
          {way === 'time' && details}
        </div>
      </div>
      <div className="actions">
        <button className="primary" disabled={!ready} onClick={compare}>Compare</button>
        <button onClick={() => run('get_state')}>Refresh</button>
      </div>
      <p className="muted">Nothing is saved or changed in either version. Leave Fusion alone
        while it compares, because it switches between the two to take pictures.</p>
    </>
  )
}
