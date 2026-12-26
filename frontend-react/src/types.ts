export const profiles = {
  employee: 'Employee', engineering: 'Engineering', finance: 'Finance',
  hr: 'HR', it_support: 'IT Support', accounts: 'Accounts',
}
export type Profile = keyof typeof profiles
type Department = Exclude<Profile, 'employee'>

export interface Session {
  session_id: string
  session_token: string
  display_name: string
  profile: Profile
  demo: true
}

export interface Question {
  request_id: string
  question: string
  department: Department | null
}

export interface Citation {
  source_id: string
  document_id: string
  chunk_id: string
  department: Department
  heading_path: string[]
  title: string
  source_url: string
  line_start: number
  line_end: number
}

export interface Ticket {
  ticket_id: string
  question_id: string
  assigned_department: Department | null
  status: 'simulated_open' | 'simulated_triage'
  escalation_reason: string
  rag_attempt_count: number
  simulated: true
  confirmation: string
}

export interface TicketDetails extends Ticket {
  created_at: string
}

export interface Workflow {
  session_id: string
  workflow_id: string
  question_id: string
  question: string
  answer: string | null
  answer_type: 'knowledge_base' | 'general_ai' | null
  answer_status: 'answered' | 'insufficient_evidence' | 'clarification_required' | null
  citations: Citation[]
  rag_attempt_count: number
  max_rag_attempts: 3
  workflow_status: 'awaiting_feedback' | 'awaiting_clarification' | 'resolved' | 'escalated' | 'failed'
  pending_action: 'feedback' | 'clarification' | null
  feedback_action_id: string | null
  clarification_question: string | null
  ticket_id: string | null
  ticket: Ticket | null
  history: {role: 'user' | 'assistant'; text: string}[]
  latency_ms: number
}

export type Reply =
  | { kind: 'feedback'; satisfied: boolean; reason?: string }
  | { kind: 'clarification'; clarification: string }
  | { kind: 'escalate' }

export type PendingAction = Reply & {
  request_id: string
  feedback_action_id: string
}

// Only the current answer includes these fields in ChatResponse.
export type Answer = Pick<Workflow, 'answer' | 'answer_type' | 'answer_status' | 'citations' | 'rag_attempt_count'>
export type AnswerHistory = Record<number, Answer>

export interface Conversation {
  id: string
  sessionId: string
  title: string
  createdAt: number
  updatedAt: number
  status: Workflow['workflow_status']
  // Available for search only after an authorized response in this page.
  question?: string
}
