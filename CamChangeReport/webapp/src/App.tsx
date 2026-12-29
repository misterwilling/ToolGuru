import { useEffect, useState } from 'react'
import { onFusionPush, sendToFusion } from './api/fusionBridge'
import { AreaBlock, GeneralNote, type Marks } from './components/Changes'
import { VersionPicker } from './components/VersionPicker'
import type { AppState } from './types'
import { hiddenCount, isAppState, fileLabel } from './utils'

export function App() {
  const [state, setState] = useState<AppState | null>(null)
  const [bridgeError, setBridgeError] = useState('')

  async function run(action: string, data?: unknown): Promise<void> {
    const result = await sendToFusion(action, data)
    if (isAppState(result)) {
      setState(result)
      setBridgeError('')
    } else {
      setBridgeError('Fusion did not answer. See View → Text Commands.')
    }
  }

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
  const marks: Marks = {
    notes,
    setNote: (id, text) => void run('set_note', { id, text }),
    setHidden: (id, hidden) => void run('set_hidden', { id, hidden }),
  }
  const leftOut = hiddenCount(notes)

  return (
    <div className="app">
      <header>
        <h1>CAM Change Report</h1>
        {comparison && (
          <div className="actions">
            <button onClick={() => run('close_comparison')}>Pick another version</button>
            <button className="primary" onClick={() => run('make_report')}>Make PDF report</button>
          </div>
        )}
      </header>
      {(state.error || bridgeError) && <div className="message error" role="alert">{state.error || bridgeError}</div>}
      {state.notice && <div className="message notice" role="status">{state.notice}</div>}
      {state.progress && <div className="message notice" role="status">{state.progress}</div>}

      {!comparison && <VersionPicker state={state} busy={state.progress !== ''} run={run} />}
      {comparison && (
        <>
          <p><b>{comparison.job}</b> <span className="muted">
            {fileLabel(comparison.before)} <br />{fileLabel(comparison.after)}</span></p>
          <p><b>{state.summary.join(' · ')}</b></p>
          <p className="muted">
            {state.pictures > 0 ? `${state.pictures} before and after picture ${state.pictures === 1 ? 'pair goes' : 'pairs go'} in the report.` : 'No pictures in this report.'}
            {leftOut > 0 && ` ${leftOut} left out.`}
          </p>
          {comparison.warnings.map((text) => <div key={text} className="message warning">{text}</div>)}
          <GeneralNote key={comparison.after.id + comparison.before.saved_on} marks={marks} />
          <ul>{state.headlines.map(([lead, text]) => <li key={lead + text}><b>{lead}.</b> {text}</li>)}</ul>
          {comparison.check.length > 0 && (
            <section>
              <h2>Check before reuse</h2>
              <ul>{comparison.check.map((text) => <li key={text}>{text}</li>)}</ul>
            </section>
          )}
          <h2>Area by area</h2>
          {comparison.areas.length === 0 && <p>No change was found in the operations.</p>}
          {comparison.areas.map((area) => <AreaBlock key={area.id} area={area} marks={marks} />)}
        </>
      )}
    </div>
  )
}
