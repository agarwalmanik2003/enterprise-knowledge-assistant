import { useState } from 'react'
import { Headphones, ThumbsDown, ThumbsUp } from 'lucide-react'
import type { Reply } from '../../types'

export function AttemptIndicator({ count }: { count: number }) {
  const stages = ['Direct RAG', 'Corrective RAG', 'Advanced RAG']
  return <span className="attempt text-xs text-muted">
    <span aria-hidden="true">{stages.map((stage, i) =>
      <i key={stage} className={i < count ? 'filled' : ''} />)}</span>
    Attempt {count}/3 · {stages[count - 1]}
  </span>
}

interface Controls {
  disabled: boolean
  onReply: (reply: Reply) => void
}

function HumanSupport({ disabled, onReply }: Controls) {
  return <button className="small support" type="button" disabled={disabled}
    onClick={() => onReply({ kind: 'escalate' })}>
    <Headphones size={15} />Request human support <span className="text-xs">(simulated)</span>
  </button>
}

export function FeedbackCard(props: Controls) {
  const [editing, setEditing] = useState(false)
  const [reason, setReason] = useState('')
  return (
    <section className="feedback" aria-label="Feedback">
      <strong>Are you satisfied with this answer?</strong>
      <div className="flex flex-wrap gap-2">
        <button className="small" disabled={props.disabled} onClick={() => props.onReply({ kind: 'feedback', satisfied: true })}>
          <ThumbsUp size={15} />Yes
        </button>
        <button className="small" disabled={props.disabled} aria-expanded={editing} onClick={() => setEditing(!editing)}>
          <ThumbsDown size={15} />No
        </button>
        <HumanSupport {...props} />
      </div>
      {editing && <form className="grid gap-2" onSubmit={e => {
        e.preventDefault()
        props.onReply({ kind: 'feedback', satisfied: false, reason: reason.trim() || undefined })
      }}>
        <label>What was missing? (optional)
          <textarea autoFocus disabled={props.disabled} rows={2} maxLength={1500} value={reason} onChange={e => setReason(e.target.value)} />
        </label>
        <button className="small primary justify-self-start" disabled={props.disabled}>Submit feedback</button>
      </form>}
    </section>
  )
}

export function ClarificationCard({ question, ...props }: Controls & {question: string}) {
  const [reply, setReply] = useState('')
  return <form className="feedback" onSubmit={e => {
    e.preventDefault()
    if (reply.trim()) props.onReply({ kind: 'clarification', clarification: reply.trim() })
  }}>
    <label><strong>{question}</strong>
      <textarea disabled={props.disabled} rows={2} maxLength={1500} value={reply} onChange={e => setReply(e.target.value)} placeholder="Add details…" />
    </label>
    <div className="flex flex-wrap gap-2">
      <button className="small primary" disabled={!reply.trim() || props.disabled}>Send clarification</button>
      <HumanSupport {...props} />
    </div>
  </form>
}
