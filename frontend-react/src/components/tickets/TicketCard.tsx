import { Ticket as TicketIcon } from 'lucide-react'
import { profiles, type Ticket, type TicketDetails } from '../../types'

export function TicketCard({ ticket }: { ticket: Ticket | TicketDetails }) {
  return <article className="feedback" aria-label="Simulated support ticket">
    <div className="flex flex-wrap items-center gap-2">
      <TicketIcon size={18} className="accent" />
      <strong>Simulated support ticket</strong>
      <span className="badge capitalize">{ticket.status.replaceAll('_', ' ')}</span>
    </div>
    <p>{ticket.escalation_reason}</p>
    <dl className="ticket-details">
      <dt>Ticket ID</dt><dd className="font-mono text-xs">{ticket.ticket_id}</dd>
      {'created_at' in ticket && <>
        <dt>Created</dt><dd><time dateTime={ticket.created_at}>{new Date(ticket.created_at).toLocaleString()}</time></dd>
      </>}
      <dt>Assigned to</dt><dd>{ticket.assigned_department ? profiles[ticket.assigned_department] : 'Unassigned'}</dd>
      <dt>RAG attempts</dt><dd>{ticket.rag_attempt_count}</dd>
    </dl>
    <p className="text-sm text-muted">{ticket.confirmation}</p>
  </article>
}
