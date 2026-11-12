import { useEffect, useState } from 'react'
import { actorLabel } from '../../lib/workflow.js'
import Icon from './Icons.jsx'

const STATE_TEXT = { done: 'Done', current: 'Next step', blocked: 'Waiting', upcoming: 'Later', alert: 'Needs attention' }

// The agreement-to-payment path, drawn from the backend's real state.
// Selecting a step explains it; nothing here changes any data.
export default function WorkflowStepper({ workflow, role, onGo, loading, hideHint = false }) {
  const [openId, setOpenId] = useState(null)
  useEffect(() => setOpenId(null), [workflow?.currentId])

  if (!workflow) {
    return (
      <nav className="stepper stepper--loading" aria-label="Agreement to payment progress">
        <div className="skeleton skeleton--bar" />
      </nav>
    )
  }
  const selected = workflow.stages.find((s) => s.id === (openId ?? workflow.currentId)) ?? workflow.stages[0]
  const waiting = selected.waitingOn?.length ? selected.waitingOn : null
  const mine = selected.actor === role || selected.actor === 'both' || selected.actor === 'either' || waiting?.includes(role)

  return (
    <nav className={`stepper${loading ? ' is-refreshing' : ''}`} aria-label="Agreement to payment progress">
      <ol className="stepper__track">
        {workflow.stages.map((s, i) => (
          <li key={s.id} className={`stepper__step stepper__step--${s.state}${openId === s.id ? ' is-selected' : ''}`}>
            <button type="button" className="stepper__button" onClick={() => setOpenId(openId === s.id ? null : s.id)} aria-current={s.id === workflow.currentId ? 'step' : undefined}
              aria-expanded={openId === s.id} aria-controls="stepper-detail">
              <span className="stepper__dot" aria-hidden="true">
                {s.state === 'done' ? <Icon name="check" size={12} /> : s.state === 'blocked' ? <Icon name="lock" size={11} /> : s.state === 'alert' ? '!' : i + 1}
              </span>
              <span className="stepper__label">{s.label}</span>
              <span className="visually-hidden">: {STATE_TEXT[s.state]}</span>
              {s.attention && <span className="stepper__flag" title="Something new is waiting here" aria-label="Something new is waiting here" />}
            </button>
          </li>
        ))}
      </ol>

      {openId === null && !hideHint && (
        <div id="stepper-detail" className="stepper__hint">
          <span className={`stepper__state stepper__state--${selected.state}`}>{STATE_TEXT[selected.state]}</span>
          <span className="stepper__hint-text"><strong>{selected.label}:</strong> {selected.blockedBy ?? selected.summary}</span>
          {mine && !selected.blockedBy && <span className="your-turn">Your move</span>}
          <button type="button" className="link-button" onClick={() => setOpenId(selected.id)}>What does this step need?</button>
          <button type="button" className="link-button" onClick={() => onGo(selected.tab)}>{selected.action}</button>
        </div>
      )}
      {openId !== null && (
      <div id="stepper-detail" className={`stepper__detail stepper__detail--${selected.state}`} key={selected.id} aria-live="polite">
        <div className="stepper__detail-main">
          <p className="stepper__eyebrow">
            <span className={`stepper__state stepper__state--${selected.state}`}>{STATE_TEXT[selected.state]}</span>
            <span>{selected.label}</span>
            <span className="stepper__actor">{waiting ? `Waiting on: ${waiting.join(' and ')}` : `Who: ${actorLabel(selected.actor)}`}</span>
          </p>
          <p className="stepper__summary">{selected.summary}</p>
          {selected.blockedBy && selected.state !== 'done' && (
            <p className="stepper__blocked"><Icon name="lock" size={13} /> {selected.blockedBy}</p>
          )}
          <p className="stepper__todo">{selected.todo}</p>
          {selected.lastDecision && (
            <p className={`stepper__decision stepper__decision--${selected.lastDecision.decision.toLowerCase()}`}>
              Latest decision: <strong>{selected.lastDecision.decision}</strong> · {selected.lastDecision.reason}. {selected.lastDecision.explanation}
            </p>
          )}
        </div>
        <div className="stepper__detail-side">
          {mine && !selected.blockedBy && selected.state !== 'done' && <span className="your-turn">Your move</span>}
          <button type="button" className={`button${selected.state === 'current' && mine ? '' : ' button--secondary'}`} onClick={() => onGo(selected.tab)}>
            {selected.state === 'done' ? `Open ${selected.label.toLowerCase()}` : selected.action} <Icon name="arrow" size={13} />
          </button>
          <button type="button" className="button button--ghost" onClick={() => setOpenId(null)}>Close</button>
        </div>
      </div>
      )}
    </nav>
  )
}
