import { useEffect, useRef, useState } from 'react'
import { AlertCircle, BrainCircuit, Check, Copy, LoaderCircle, ShieldCheck, Sparkles } from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { AttemptIndicator, ClarificationCard, FeedbackCard } from '../feedback/Feedback'
import { SourceList } from '../sources/SourceList'
import { TicketCard } from '../tickets/TicketCard'
import type { Answer, AnswerHistory, Workflow } from '../../types'
import type { useChat } from '../../useChat'

export function MarkdownResponse({ text }: { text: string }) {
  return <div className="markdown">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml disallowedElements={['img', 'a']} unwrapDisallowed
      components={{
        table: ({ children }) => <div className="wide" tabIndex={0} role="region" aria-label="Scrollable table"><table>{children}</table></div>,
        pre: ({ children }) => <pre tabIndex={0}>{children}</pre>,
      }}>{text}</Markdown>
  </div>
}

function CopyAnswer({ text }: { text: string }) {
  const [label, setLabel] = useState('Copy answer')
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setLabel('Copied')
    } catch { setLabel('Copy failed. Select the text manually.') }
  }
  return <button className="copy" onClick={copy} aria-live="polite">
    {label === 'Copied' ? <Check size={15} /> : <Copy size={15} />}{label}
  </button>
}

// The API includes a plain-text warning for clients without a dedicated guidance label.
// Replace only that exact prefix on screen. Copy retains the complete response.
const generalPrefix = 'General AI guidance\n\nThe knowledge base attempts did not resolve your question. '
  + 'Here is general AI guidance that is not verified against company documentation.\n\n'

export function AssistantMessage({ message, name }: { message: Answer; name: string }) {
  const general = message.answer_type === 'general_ai'
  const body = general && message.answer?.startsWith(generalPrefix)
    ? message.answer.slice(generalPrefix.length) : message.answer
  return <article className={general ? 'answer general' : 'answer'}>
    <div className="flex flex-wrap items-center gap-3">
      <BrainCircuit size={22} className="accent" /><strong>{name}</strong>
      <span className="badge">{general ? <Sparkles size={15} /> : <ShieldCheck size={15} />}
        {general ? 'General AI' : 'Knowledge base'}</span>
      {general ? <span className="text-xs text-muted">RAG attempts {message.rag_attempt_count}/3</span>
        : <AttemptIndicator count={message.rag_attempt_count} />}
    </div>
    {general && <p className="notice">General AI guidance — not verified against company documentation.</p>}
    {message.answer_status === 'insufficient_evidence' && <strong>Insufficient evidence</strong>}
    {body && <MarkdownResponse text={body} />}
    {!general && <SourceList citations={message.citations} />}
    {message.answer && <CopyAnswer key={message.answer} text={message.answer} />}
  </article>
}

export function UserMessage({ text }: { text: string }) {
  return <article className="user-message" aria-label="Your message">{text}</article>
}

function Conversation({ view, answers, name }: { view: Workflow; answers: AnswerHistory; name: string }) {
  const last = view.history.at(-1)
  // The API appends the pending clarification to history as well as returning its own field.
  const history = last?.role === 'assistant' && last.text === view.clarification_question
    ? view.history.slice(0, -1) : view.history
  return <>
    {!history.length && <UserMessage text={view.question} />}
    {history.map((m, i) => m.role === 'user'
      ? <UserMessage key={i} text={m.text} />
      : answers[i] ? <AssistantMessage key={i} message={answers[i]} name={name} />
      : <MarkdownResponse key={i} text={m.text} />)}
    {!history.some(m => m.role === 'assistant' && m.text === view.answer)
      && (view.answer || view.answer_status === 'insufficient_evidence') &&
      <AssistantMessage message={view} name={name} />}
  </>
}

type Chat = ReturnType<typeof useChat>

function Interaction({ chat }: { chat: Chat }) {
  const { view, action, confirmedTicket, busy, wait } = chat
  if (!view) return null
  const ticket = confirmedTicket ?? view.ticket
  if (ticket) return <TicketCard ticket={ticket} />
  const controls = { disabled: !!busy || !!wait || !!action, onReply: chat.respond }
  return <div className="grid min-w-0 gap-2">
    <div className="flex flex-wrap items-center gap-3 text-sm text-muted" role="status">
      <span className="badge capitalize">{view.workflow_status.replaceAll('_', ' ')}</span>
      {view.workflow_status === 'failed' && <span>The workflow paused. Check its status before retrying.</span>}
    </div>
    {view.workflow_status === 'awaiting_feedback' &&
      <FeedbackCard key={view.feedback_action_id} {...controls} />}
    {view.workflow_status === 'awaiting_clarification' && view.clarification_question &&
      <ClarificationCard key={view.feedback_action_id} question={view.clarification_question} {...controls} />}
  </div>
}

export function ChatMessages({ chat, name }: { chat: Chat; name: string }) {
  const { view, pending, action, busy, error, wait } = chat
  const scroller = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const box = scroller.current
    if (!box) return
    // Keep the beginning of long answers readable, even on small screens.
    const newest = Array.from(box.querySelectorAll<HTMLElement>('.answer')).at(-1)
    const top = !error && !busy && !action && view?.workflow_status === 'awaiting_feedback' && newest
      ? box.scrollTop + newest.getBoundingClientRect().top - box.getBoundingClientRect().top - 16
      : box.scrollHeight
    box.scrollTo({ top, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
  }, [view, busy, error, action])
  return <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto" tabIndex={0} aria-label="Conversation" role="region">
    <div className="content thread">
      {view ? <Conversation view={view} answers={chat.answers ?? {}} name={name} /> : pending && <UserMessage text={pending.question} />}
      <Interaction chat={chat} />
      {busy ? <p role="status" className="flex items-center gap-2 text-muted">
        <LoaderCircle className="motion-safe:animate-spin" size={16} />{busy}
      </p> : <>
        {error && <div role="alert" className="notice flex items-center gap-3">
          <AlertCircle size={18} />{error.message}
        </div>}
        {(pending || action) && <div className="flex flex-wrap gap-3 items-center text-sm">
          <button className="small" disabled={!!wait} onClick={() => action ? chat.respond() : chat.send()}>Retry same request</button>
          {wait ? <span>Retry in {wait}s</span> : <span className="text-muted">Reuses the request ID. Failed generation may resume.</span>}
        </div>}
        {chat.workflowId && (error || action || view?.workflow_status === 'failed') &&
          <button className="small justify-self-start" disabled={!!wait} onClick={chat.refresh}>
            Refresh workflow{wait ? ' in ' + wait + 's' : ''}
          </button>}
      </>}
    </div>
  </div>
}
