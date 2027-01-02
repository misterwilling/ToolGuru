import { useEffect, useState } from 'react'
import { onFusionPush, sendToFusion } from './api/fusionBridge'
import { AreaBlock, GeneralNote, type Marks } from './components/Changes'
import { VersionPicker } from './components/VersionPicker'
import type { AppState, Note } from './types'
import { hiddenCount, isAppState, fileLabel } from './utils'

export function App() {
  const [state, setState] = useState<AppState | null>(null)
  const [bridgeError, setBridgeError] = useState('')
  // Kept here, so that they are still filled in after looking at a comparison.
  const [time, setTime] = useState('')
  const [who, setWho] = useState('')
  const [chosen, setChosen] = useState<number | null>(null)

  async function run(action: string, data?: unknown): Promise<void> {
    const result = await sendToFusion(action, data)
    if (isAppState(result)) {
      setState(result)
      setBridgeError('')
    } else {
      setBridgeError('Fusion did not answer. See View → Text Commands.')
    }
  }

  /** Shown at once: waiting for Fusion would move the buttons under the mouse. */
  function mark(id: string, change: Note): void {
    setState((s) => s && { ...s, notes: { ...s.notes, [id]: { ...s.notes[id], ...change } } })
  }

  const jobId = state?.job?.id
  useEffect(() => setChosen(null), [jobId])   // the version numbers are of one program

  const theme = state?.theme
  useEffect(() => {
    if (theme) document.documentElement.dataset.theme = theme
  }, [theme])

  useEffect(() => {
    onFusionPush((action, data) => {
      if (action === 'state' && isAppState(data)) setState(data)
    })
    void run('get_state')
  }, [])

  if (!state) return <div className="app">{bridgeError || 'Loading…'}</div>

  const { comparison, notes } = state
  const busy = state.progress !== ''
  const marks: Marks = {
    notes,
    setNote: (id, text) => { mark(id, { text: text.trim() }); void run('set_note', { id, text }) },
    setHidden: (id, hidden) => { mark(id, { hidden }); void run('set_hidden', { id, hidden }) },
  }
  const leftOut = comparison ? hiddenCount(comparison.areas, notes) : 0

  return (
    <div className="app">
      <header>
        <h1>CAM Change Report</h1>
        {comparison && (
          <div className="actions">
            <button disabled={busy} onClick={() => run('close_comparison')}>Pick another version</button>
            <button className="primary" disabled={busy} onClick={() => run('make_report')}>Make PDF report</button>
          </div>
        )}
        {(state.error || bridgeError) && <div className="message error" role="alert">{state.error || bridgeError}</div>}
        {state.notice && <div className="message notice" role="status">{state.notice}</div>}
        {busy && <div className="message notice" role="status">{state.progress}</div>}
      </header>

      {!comparison && (busy
        ? <p className="muted">Leave Fusion alone until this is done. It switches between the two versions to take pictures.</p>
        : <VersionPicker state={state} run={run} time={time} setTime={setTime} who={who} setWho={setWho}
            chosen={chosen} setChosen={setChosen} />)}
      {comparison && (
        <>
          <p><b>{comparison.job}</b> <span className="muted">
            {fileLabel(comparison.before)} <br />{fileLabel(comparison.after)}</span></p>
          <p><b>{state.summary.join(' · ')}</b></p>
          {comparison.warnings.map((text) => <div key={text} className="message warning">{text}</div>)}
          <GeneralNote key={comparison.after.id + comparison.before.saved_on} marks={marks} />
          <h2>Main changes</h2>
          <ul>{state.headlines.map(([lead, text]) => <li key={lead + text}><b>{lead}.</b> {text}</li>)}</ul>
          {comparison.check.length > 0 && (
            <section>
              <h2>Check before reuse</h2>
              <ul>{comparison.check.map((text) => <li key={text}>{text}</li>)}</ul>
            </section>
          )}
          <h2>Area by area</h2>
          {comparison.areas.length === 0
            ? <p>No change was found in the operations.</p>
            : <p className="muted">Add a reason where it helps the programmer, and leave out what they do not need.
                Then press Make PDF report.{leftOut > 0 && ` ${leftOut} left out.`}</p>}
          {comparison.areas.map((area) => (
            <AreaBlock key={area.id} area={area} marks={marks} shown={state} />
          ))}
        </>
      )}
    </div>
  )
}
