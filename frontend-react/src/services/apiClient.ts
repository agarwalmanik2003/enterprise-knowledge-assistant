import { profiles, type Answer, type PendingAction, type Ticket, type TicketDetails, type Profile, type Question, type Session, type Workflow } from '../types'

// Keep authorization on this origin. BACKEND_ORIGIN configures Vite's proxy.
const base = '/api/v1'
const messages: Record<number, string> = {
  0: 'Cannot reach the backend. Check your connection and the FastAPI server.',
  400: 'Invalid request. Check the details and try again.',
  401: 'Your demo session expired or is invalid. Send a new question to reconnect.',
  403: 'This operation is not allowed for your session.',
  404: 'This conversation is unavailable to your session.',
  408: 'The request timed out. Delivery is uncertain.',
  409: 'The request may still be processing or the workflow changed. Check again shortly.',
  422: 'Check your text and the server’s length limit.',
  429: 'Rate limit reached. Wait before retrying.',
  500: 'The backend is unavailable or returned a server error.',
  502: 'The model response failed validation.',
  503: 'A backend service is unavailable. Please try again later.',
  504: 'The gateway timed out. Delivery is uncertain.',
}

export class ApiError extends Error {
  status: number
  workflowId?: string
  retryAt: number
  constructor(status: number, workflowId?: string, retryAt = 0) {
    super(messages[status] ?? 'The API returned an unexpected response.')
    this.status = status
    this.workflowId = workflowId
    this.retryAt = retryAt
  }
}

export function uuid(value: unknown): value is string {
  return typeof value === 'string' && /^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value)
}

function retryTime(header: string | null) {
  if (!header) return 0
  const time = /^\d+$/.test(header) ? Date.now() + Number(header) * 1000 : Date.parse(header)
  return Number.isFinite(time) ? time : 0
}

async function request(path: string, session?: Session, body?: object, retry = false) {
  const headers = new Headers()
  if (session) headers.set('Authorization', 'Bearer ' + session.session_token)
  if (body) headers.set('Content-Type', 'application/json')
  if (retry) headers.set('X-Retry-Failed', '1')
  const signal = AbortSignal.timeout(session ? 180000 : 8000)
  try {
    const response = await fetch(path, {
      method: body ? 'POST' : 'GET', headers, signal, cache: 'no-store',
      redirect: 'error', credentials: 'omit', body: JSON.stringify(body),
    })
    const raw = await response.text()
    let data
    try { data = JSON.parse(raw) } catch { /* A proxy may return a non-JSON error. */ }
    if (!response.ok) {
      throw new ApiError(response.status, uuid(data?.workflow_id) ? data.workflow_id : undefined,
        retryTime(response.headers.get('Retry-After')))
    }
    if (!data || typeof data !== 'object') throw new ApiError(-1)
    return data
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError(signal.aborted ? 408 : 0)
  }
}

export async function health(): Promise<'ok' | 'degraded'> {
  const data = await request('/health')
  if (!['ok', 'degraded'].includes(data.status)) throw new ApiError(-1)
  return data.status
}

export function validSession(data: Session | undefined): data is Session {
  return !!data && data.demo === true && uuid(data.session_id) && Object.hasOwn(profiles, data.profile)
    && typeof data.display_name === 'string' && typeof data.session_token === 'string' && !!data.session_token
}

export async function createSession(profile: Profile): Promise<Session> {
  const data = await request(base + '/sessions', undefined, { profile })
  if (!validSession(data) || data.profile !== profile) throw new ApiError(-1)
  return data
}

export function validAnswer(view: Answer) {
  return !!view && Number.isInteger(view.rag_attempt_count) && view.rag_attempt_count >= 0 && view.rag_attempt_count <= 3
    && (view.answer === null || typeof view.answer === 'string')
    && [null, 'knowledge_base', 'general_ai'].includes(view.answer_type)
    && [null, 'answered', 'insufficient_evidence', 'clarification_required'].includes(view.answer_status)
    && Array.isArray(view.citations) && view.citations.every(c =>
      typeof c?.source_id === 'string' && typeof c.title === 'string' && typeof c.source_url === 'string'
      && typeof c.document_id === 'string' && Array.isArray(c.heading_path) && c.heading_path.every(h => typeof h === 'string')
      && Number.isInteger(c.line_start) && Number.isInteger(c.line_end))
}

function checkTicket(ticket: Ticket, id: string) {
  if (!ticket || !uuid(ticket.ticket_id) || !uuid(ticket.question_id) || ticket.question_id !== id || ticket.simulated !== true
    || !['simulated_open', 'simulated_triage'].includes(ticket.status)
    || typeof ticket.escalation_reason !== 'string' || typeof ticket.confirmation !== 'string'
    || !Number.isInteger(ticket.rag_attempt_count)
    || !(ticket.assigned_department === null || Object.hasOwn(profiles, ticket.assigned_department))) {
    throw new ApiError(-1)
  }
  return ticket
}

function checked(view: Workflow, session: Session, expected?: string) {
  if (!uuid(view.workflow_id) || (expected && view.workflow_id !== expected)
    || view.session_id !== session.session_id || view.question_id !== view.workflow_id
    || typeof view.question !== 'string' || !validAnswer(view) || view.max_rag_attempts !== 3
    || !['awaiting_feedback','awaiting_clarification','resolved','escalated','failed'].includes(view.workflow_status)
    || !(view.clarification_question === null || typeof view.clarification_question === 'string')
    || !Array.isArray(view.history) || !view.history.every(m => typeof m?.text === 'string' && ['user','assistant'].includes(m.role))
    || (view.workflow_status === 'awaiting_feedback' && (view.pending_action !== 'feedback' || !uuid(view.feedback_action_id)))
    || (view.workflow_status === 'awaiting_clarification' && (view.pending_action !== 'clarification'
      || !uuid(view.feedback_action_id) || !view.clarification_question))) throw new ApiError(-1)
  if (view.workflow_status === 'escalated') {
    if (!view.ticket || checkTicket(view.ticket, view.workflow_id).ticket_id !== view.ticket_id) throw new ApiError(-1)
  } else if (view.ticket || view.ticket_id) throw new ApiError(-1)
  return view
}

export async function submit(session: Session, question: Question, retry: boolean) {
  return checked(await request(base + '/chat', session, question, retry), session)
}

export async function restore(session: Session, id: string) {
  if (!uuid(id)) throw new ApiError(-1)
  return checked(await request(base + '/chat/' + id, session), session, id)
}

export async function resume(session: Session, id: string, action: PendingAction): Promise<Workflow | Ticket> {
  const { kind, ...body } = action
  if (!uuid(id) || !uuid(body.request_id) || !uuid(body.feedback_action_id)
    || !['feedback', 'clarification', 'escalate'].includes(kind)) throw new ApiError(-1)
  const data = await request(base + '/chat/' + id + '/' + kind, session, body)
  // Explicit escalation returns a Ticket. Feedback and clarification return a full workflow.
  return kind === 'escalate' ? checkTicket(data, id) : checked(data, session, id)
}

function checkedDetails(data: TicketDetails, questionId: string) {
  checkTicket(data, questionId)
  if (typeof data.created_at !== 'string' || !Number.isFinite(Date.parse(data.created_at))
    || !/(Z|[+-]\d\d:\d\d)$/.test(data.created_at)) throw new ApiError(-1)
  return data
}

export async function listTickets(session: Session): Promise<TicketDetails[]> {
  const data = await request(base + '/tickets', session)
  if (!Array.isArray(data)) throw new ApiError(-1)
  return data.map(ticket => checkedDetails(ticket, ticket?.question_id))
}

export async function getTicket(session: Session, selected: Ticket): Promise<TicketDetails> {
  if (!uuid(selected.ticket_id)) throw new ApiError(-1)
  const ticket = checkedDetails(await request(base + '/tickets/' + selected.ticket_id, session), selected.question_id)
  if (ticket.ticket_id !== selected.ticket_id) throw new ApiError(-1)
  return ticket
}
