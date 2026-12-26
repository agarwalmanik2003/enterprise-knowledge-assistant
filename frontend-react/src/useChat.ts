import { useEffect, useRef, useState } from 'react'
import { archive, emptyLibrary, forget, indexWorkflow, readLibrary, type Library } from './history'
import * as api from './services/apiClient'
import type { AnswerHistory, PendingAction, Profile, Question, Reply, Session, Ticket, Workflow } from './types'

interface Resume {
  library: Library
  profile: Profile
  session?: Session
  workflowId?: string
  pending?: Question
  action?: PendingAction
  answers?: AnswerHistory
  retryAt: number
}
interface State extends Resume {
  checking?: boolean
  historyError?: boolean
  view?: Workflow
  confirmedTicket?: Ticket
  busy?: string
  error?: api.ApiError
}

const key = 'nexus-current'
function load(): State {
  const empty: State = { profile: 'employee', retryAt: 0, library: emptyLibrary() }
  try {
    const saved: Resume = JSON.parse(sessionStorage.getItem(key) || 'null')
    if (!api.validSession(saved?.session) || saved.profile !== saved.session.profile) return empty
    const { session, workflowId, pending, retryAt, action, answers } = saved
    return {
      library: readLibrary(saved.library, session),
      session, profile: session.profile, retryAt: Number.isFinite(retryAt) ? retryAt : 0,
      workflowId: api.uuid(workflowId) ? workflowId : undefined,
      action: api.uuid(workflowId) && api.uuid(action?.feedback_action_id) && api.uuid(action?.request_id)
        && action && ['feedback', 'clarification', 'escalate'].includes(action.kind) ? action : undefined,
      answers: api.uuid(workflowId) ? answers : undefined,
      pending: api.uuid(pending?.request_id) && typeof pending?.question === 'string' ? pending : undefined,
    }
  } catch { return empty }
}

// Keep prior citations only for matching assistant turns in the authorized server history.
// Position matters because separate attempts can return identical text.
function matchAnswers(view: Workflow, previous?: AnswerHistory) {
  const answers: AnswerHistory = {}
  let latest = -1
  view.history.forEach((message, index) => {
    if (message.role !== 'assistant') return
    if (index === view.history.length - 1 && message.text === view.clarification_question) return
    const saved = previous?.[index]
    if (saved && api.validAnswer(saved) && saved.answer === message.text) answers[index] = saved
    if (message.text === view.answer) latest = index
  })
  if (latest >= 0) {
    const { answer, answer_type, answer_status, citations, rag_attempt_count } = view
    answers[latest] = { answer, answer_type, answer_status, citations, rag_attempt_count }
  }
  return answers
}

function save({ library, session, profile, workflowId, pending, retryAt, action, answers }: Resume) {
  try {
    const entries = library.entries.map(({ question: _question, ...entry }) => entry)
    if (session) sessionStorage.setItem(key, JSON.stringify({ session, profile, workflowId, pending, retryAt, action, answers,
      library: { entries, recovery: library.recovery } }))
    else sessionStorage.removeItem(key)
  } catch {
    // A full storage quota must not bring back an older identity on reload.
    try { sessionStorage.removeItem(key) } catch { /* Storage blocked. Use memory only. */ }
  }
}

export function useChat() {
  const [state, render] = useState(load)
  // A synchronous guard closes the gap before React renders disabled controls.
  const current = useRef(state)
  const generation = useRef(0)
  const opening = useRef<Promise<Session> | undefined>(undefined)

  function update(next: State) {
    current.current = next
    save(next)
    render(next)
  }

  function leave(old: State) {
    return archive(old.library, old.workflowId, old, old.view)
  }

  function reset(profile?: Profile) {
    generation.current++
    const old = current.current
    if (profile) opening.current = undefined
    update({ profile: profile ?? old.profile, session: profile ? undefined : old.session, retryAt: old.retryAt,
      library: profile ? emptyLibrary() : leave(old) })
  }

  function selectChat(id: string) {
    const old = current.current
    if (!old.session || !old.library.entries.some(entry => entry.id === id && entry.question)) return
    if (old.workflowId === id) return void refresh()
    generation.current++
    const library = leave(old)
    const data = library.recovery[id]
    update({ session: old.session, profile: old.profile, retryAt: old.retryAt, library,
      workflowId: id, answers: data?.answers, action: data?.action, pending: data?.pending })
    void refresh()
  }

  function rename(id: string, value: string) {
    const title = value.trim().slice(0, 100)
    if (!title) return
    const old = current.current
    const entries = old.library.entries.map(entry => entry.id === id ? { ...entry, title } : entry)
    update({ ...old, library: { ...old.library, entries } })
  }

  function remove(id: string) {
    const old = current.current
    const library = forget(old.library, id)
    if (id === old.workflowId) {
      generation.current++
      update({ library, profile: old.profile, session: old.session, retryAt: old.retryAt })
    } else update({ ...old, library })
  }

  function expire(session: Session) {
    if (session.session_id !== current.current.session?.session_id) return
    generation.current++
    opening.current = undefined
    fail(new api.ApiError(401))
  }

  // Reauthorize saved titles on reload, one at a time. Only the active chat uses refresh().
  async function checkHistory() {
    const { session, workflowId, library } = current.current
    const unseen = library.entries.filter(entry => entry.id !== workflowId && !entry.question)
    if (!session || !unseen.length) return
    update({ ...current.current, checking: true, historyError: false })
    let unavailable = false
    for (const { id } of unseen) {
      if (current.current.session !== session) return
      try {
        const view = await api.restore(session, id)
        const old = current.current
        if (old.session !== session) return
        if (old.library.entries.some(item => item.id === id && !item.question)) {
          update({ ...old, library: indexWorkflow(old.library, view, false) })
        }
      } catch (error) {
        if (current.current.session !== session) return
        if (error instanceof api.ApiError && error.status === 401) return expire(session)
        if (error instanceof api.ApiError && [403, 404].includes(error.status)) remove(id)
        else { unavailable = true; break }
      }
    }
    if (current.current.session === session) update({ ...current.current, checking: false, historyError: unavailable })
  }

  // A late denial still invalidates that session or chat, even if another chat is open.
  function backgroundFailure(error: unknown, session?: Session, id?: string) {
    if (!session || current.current.session !== session || !(error instanceof api.ApiError)) return
    if (error.status === 401) expire(session)
    else if (id && [403, 404].includes(error.status)) remove(id)
  }

  // A late successful POST belongs to its original chat, never to the active screen.
  function rememberBackground(session: Session, view: Workflow, initial = false) {
    const old = current.current
    if (old.session !== session || old.workflowId === view.workflow_id) return
    if (!initial && !old.library.entries.some(entry => entry.id === view.workflow_id)) return
    const library = indexWorkflow(old.library, view, true)
    update({ ...old, library })
  }

  function accept(view: Workflow) {
    const { session, profile, pending, retryAt, action, answers, error } = current.current
    const confirmedTicket = current.current.confirmedTicket
    if (confirmedTicket && view.ticket_id !== confirmedTicket.ticket_id) {
      fail(new api.ApiError(-1), true)
      return
    }
    const failed = view.workflow_status === 'failed'
    // An unchanged interrupt means an uncertain POST may still need an explicit retry.
    const outstanding = action && (failed || (view.pending_action && view.feedback_action_id === action.feedback_action_id))
    const old = current.current
    const library = indexWorkflow(old.library, view, !!action || !!pending)
    // The active workflow now owns these fields. Drop its archived copy.
    library.recovery = { ...library.recovery }
    delete library.recovery[view.workflow_id]
    update({ library, checking: old.checking, historyError: old.historyError, session, profile, view, workflowId: view.workflow_id, retryAt,
      answers: matchAnswers(view, answers),
      action: outstanding ? action : undefined, pending: failed ? pending : undefined,
      error: failed || outstanding ? error : undefined })
  }

  function fail(reason: unknown, refreshing = false) {
    const error = reason instanceof api.ApiError ? reason : new api.ApiError(-1)
    const old = current.current
    const retryAt = Math.max(old.retryAt, error.retryAt)
    if ([401, 403, 404].includes(error.status)) {
      const library = error.status === 401 ? emptyLibrary()
        : old.workflowId ? forget(old.library, old.workflowId) : old.library
      update({ library, profile: old.profile, session: error.status === 401 ? undefined : old.session, error, retryAt })
      return
    }
    update({ ...old, error, busy: undefined, retryAt, workflowId: old.workflowId ?? error.workflowId,
      action: !refreshing && [400, 422].includes(error.status) ? undefined : old.action,
      pending: !refreshing && [400, 422].includes(error.status) ? undefined : old.pending })
  }

  async function refresh() {
    const { session, workflowId, busy } = current.current
    if (!session || !workflowId || busy) return
    const turn = generation.current
    update({ ...current.current, busy: 'Refreshing conversation…' })
    try {
      const view = await api.restore(session, workflowId)
      if (turn === generation.current) accept(view)
    } catch (error) {
      if (turn === generation.current) fail(error, true)
      else backgroundFailure(error, session, workflowId)
    }
  }

  async function respond(reply?: Reply) {
    const { session, workflowId, view, busy, retryAt, action, confirmedTicket } = current.current
    if (!session || !workflowId || busy || retryAt > Date.now() || confirmedTicket) return
    let next = action
    if (reply) {
      if (action || !view?.feedback_action_id || !view.pending_action
        || view.workflow_status !== 'awaiting_' + view.pending_action
        || (reply.kind !== 'escalate' && view.pending_action !== reply.kind)) return
      next = { ...reply, request_id: crypto.randomUUID(), feedback_action_id: view.feedback_action_id }
    }
    if (!next) return
    const turn = generation.current
    const busyText = { feedback: 'Submitting feedback…', clarification: 'Sending clarification…',
      escalate: 'Requesting simulated support…' }
    update({ ...current.current, action: next, busy: busyText[next.kind], error: undefined })
    try {
      const result = await api.resume(session, workflowId, next)
      if (turn !== generation.current) {
        if ('workflow_status' in result) rememberBackground(session, result)
        return
      }
      if ('workflow_status' in result) {
        accept(result)
      } else {
        // The ticket is confirmed even if the follow-up GET fails. Never resubmit it.
        update({ ...current.current, action: undefined, busy: undefined, confirmedTicket: result })
        await refresh()
      }
    } catch (error) {
      if (turn !== generation.current) return backgroundFailure(error, session, workflowId)
      fail(error)
      // Reconcile a stale action or uncertain delivery with a read, never another POST.
      if (current.current.action && current.current.error?.status !== 429) await refresh()
    }
  }

  async function openSession(profile: Profile) {
    const promise = opening.current ??= api.createSession(profile)
    try {
      return await promise
    } finally {
      if (opening.current === promise) opening.current = undefined
    }
  }

  async function send(text?: string) {
    const old = current.current
    const question = text?.trim()
    if (old.busy || old.retryAt > Date.now()) return
    if (text !== undefined && (!question || question.length > 2000 || old.pending || old.workflowId)) return
    const pending = question ? { question, department: null, request_id: crypto.randomUUID() } : old.pending
    if (!pending) return
    const turn = generation.current
    let session = old.session
    update({ ...old, pending, error: undefined, busy: session ? 'Preparing answer…' : 'Connecting demo session…' })
    try {
      if (!session) {
        session = await openSession(old.profile)
        if (turn !== generation.current) return
        update({ ...current.current, session, busy: 'Preparing answer…' })
      }
      const view = await api.submit(session, pending, !!old.pending && !!old.session)
      if (turn === generation.current) accept(view)
      else rememberBackground(session, view, true)
    } catch (error) {
      if (turn !== generation.current) return backgroundFailure(error, session)
      fail(error)
      // A failed start can return a checkpoint ID. Only read it, never auto-retry a POST.
      if (current.current.workflowId && ![429, 400, 422].includes(current.current.error?.status ?? 0)) {
        await refresh()
      }
    }
  }

  useEffect(() => {
    void refresh()
    void checkHistory()
    return () => { generation.current++ }
  }, [])

  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    setNow(Date.now())
    if (state.retryAt <= Date.now()) return
    const timer = setInterval(() => {
      setNow(Date.now())
      if (Date.now() >= state.retryAt) clearInterval(timer)
    }, 1000)
    return () => clearInterval(timer)
  }, [state.retryAt])

  const entries = state.library.entries.filter(item => item.question && item.sessionId === state.session?.session_id)
  return { ...state, entries, selectChat, rename, remove, checkHistory, expire, reset, send, refresh, respond, wait: Math.max(0, Math.ceil((state.retryAt - now) / 1000)) }
}
