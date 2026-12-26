import type { AnswerHistory, Conversation, PendingAction, Question, Session, Workflow } from './types'
import { uuid } from './services/apiClient'

// Only needed when leaving a workflow before it has finished, or to keep prior citations.
export interface Recovery {
  answers?: AnswerHistory
  action?: PendingAction
  pending?: Question
}
export interface Library {
  entries: Conversation[]
  recovery: Record<string, Recovery>
}

export function emptyLibrary(): Library {
  return { entries: [], recovery: {} }
}

export function readLibrary(saved: Library | undefined, session: Session) {
  const library = emptyLibrary()
  if (!Array.isArray(saved?.entries)) return library
  for (const entry of saved.entries) {
    if (!uuid(entry?.id) || entry.sessionId !== session.session_id || typeof entry.title !== 'string'
      || !Number.isFinite(entry.updatedAt) || !Number.isFinite(entry.createdAt)) continue
    // Do not render stored titles before FastAPI has confirmed ownership.
    library.entries.push({ ...entry, question: undefined })
    const data = saved.recovery?.[entry.id]
    if (data) library.recovery[entry.id] = data
  }
  return library
}

export function indexWorkflow(library: Library, view: Workflow, changed: boolean): Library {
  const id = view.workflow_id
  const previous = library.entries.find(entry => entry.id === id)
  const now = Date.now()
  const title = view.question.trim().replace(/\s+/g, ' ')
  const entry: Conversation = {
    id, sessionId: view.session_id, status: view.workflow_status, question: view.question,
    title: previous?.title ?? (title.length > 60 ? title.slice(0, 59) + '…' : title),
    createdAt: previous?.createdAt ?? now,
    updatedAt: changed || previous?.status !== view.workflow_status ? now : previous.updatedAt,
  }
  const entries = [...library.entries.filter(item => item.id !== id), entry]
  return { ...library, entries: entries.sort((a,b) => b.updatedAt - a.updatedAt) }
}

export function forget(library: Library, id: string): Library {
  const recovery = { ...library.recovery }
  delete recovery[id]
  return { entries: library.entries.filter(item => item.id !== id), recovery }
}

// Only archive metadata that the latest-answer API cannot supply again.
export function archive(library: Library, id: string | undefined, data: Recovery, view?: Workflow): Library {
  if (!id || !library.entries.some(item => item.id === id)) return library
  const answers = { ...data.answers }
  if (view?.answer && !data.action) {
    const latest = view.history.map(m => m.role === 'assistant' ? m.text : null).lastIndexOf(view.answer)
    delete answers[latest]
  }
  const recovery = { ...library.recovery }
  if (Object.keys(answers).length || data.action || data.pending) {
    recovery[id] = { answers, action: data.action, pending: data.pending }
  } else delete recovery[id]
  return { ...library, recovery }
}
