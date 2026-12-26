import { useEffect, useState } from 'react'
import { ArrowLeft, ChevronRight, RefreshCw, Ticket as TicketIcon } from 'lucide-react'
import { ApiError, getTicket, listTickets } from '../../services/apiClient'
import { profiles, type Session, type TicketDetails } from '../../types'
import { TicketCard } from './TicketCard'

function department(ticket: TicketDetails) {
  return ticket.assigned_department ? profiles[ticket.assigned_department] : 'Unassigned'
}

function status(ticket: TicketDetails) {
  return ticket.status === 'simulated_open' ? 'Open' : 'Triage'
}

export function TicketsPage({ session, expire, back }: {
  session?: Session
  expire: (session: Session) => void
  back: () => void
}) {
  const [items, setItems] = useState<TicketDetails[]>([])
  const [selected, setSelected] = useState<TicketDetails>()
  const [detail, setDetail] = useState<TicketDetails>()
  const [team, setTeam] = useState('')
  const [state, setState] = useState('')
  const [loading, setLoading] = useState(!!session)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const visible = items.filter(item => (!team || department(item) === team) && (!state || status(item) === state))

  useEffect(() => {
    if (!session) return
    let cancelled = false
    setLoading(true)
    setError('')
    setDetail(undefined)
    async function load(owner: Session) {
      try {
        if (selected) {
          const result = await getTicket(owner, selected)
          if (!cancelled) setDetail(result)
        } else {
          const result = await listTickets(owner)
          if (!cancelled) {
            setItems(result)
            if (!result.some(item => department(item) === team)) setTeam('')
            if (!result.some(item => status(item) === state)) setState('')
          }
        }
      } catch (cause) {
        if (cancelled) return
        const problem = cause instanceof ApiError ? cause : new ApiError(-1)
        if (problem.status === 401) return expire(owner)
        setItems([])
        setError(problem.status === 404 ? 'This ticket is unavailable to your session.' : problem.message)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void load(session)
    return () => { cancelled = true }
  }, [session, selected, revision])

  return <section className="min-h-0 flex-1 overflow-y-auto" aria-label="Support tickets">
    <div className="tickets content">
      <button className="copy" onClick={() => selected ? setSelected(undefined) : back()}>
        <ArrowLeft size={15} />{selected ? 'All tickets' : 'Back to chat'}
      </button>
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">{selected ? 'Ticket details' : 'My Tickets'}</h1>
        {!selected && session && !error && !loading && <span className="badge">{items.length} total</span>}
        {session && <button aria-label="Refresh tickets" className="icon ml-auto" disabled={loading}
          onClick={() => setRevision(value => value + 1)}><RefreshCw size={17} /></button>}
      </div>
      <p className="text-sm text-muted">All support requests are simulated. No real team is contacted.</p>
      {!session ? <p className="notice">Start a chat to open a demo session and view its tickets.</p>
        : loading ? <div role="status" aria-label="Loading tickets" className="grid gap-3">
          {[1,2,3].map(i => <div key={i} className="skeleton" />)}
        </div> : error ? <div role="alert" className="notice flex flex-wrap items-center gap-3">
          {error}<button className="small" onClick={() => setRevision(value => value + 1)}>Try again</button>
        </div> : selected ? detail && <TicketCard ticket={detail} /> :
          !items.length ? <div className="ticket-empty"><TicketIcon size={28} />
            <strong>No tickets yet</strong><p>Simulated support requests from this session will appear here.</p>
          </div> : <>
            <div className="ticket-filters">
              <label>Department<select aria-label="Department" value={team} onChange={e => setTeam(e.target.value)}>
                <option value="">All departments</option>
                {[...new Set(items.map(department))].sort().map(label => <option key={label}>{label}</option>)}
              </select></label>
              <label>Status<select aria-label="Status" value={state} onChange={e => setState(e.target.value)}>
                <option value="">All statuses</option>
                {[...new Set(items.map(status))].sort().map(label => <option key={label}>{label}</option>)}
              </select></label>
            </div>
            {!visible.length && <p role="status" className="notice">No tickets match both filters.</p>}
            {visible.map(item => <button key={item.ticket_id} className="ticket-row" onClick={() => setSelected(item)}
              aria-label={'Open ticket ' + item.ticket_id}>
              <span className="flex flex-wrap items-center gap-2">
                <TicketIcon size={17} className="accent" /><strong>{department(item)}</strong>
                <span className="badge">{status(item)}</span><ChevronRight size={16} className="ml-auto text-muted" />
              </span>
              <span>{item.escalation_reason}</span>
              <span className="flex flex-wrap justify-between gap-2 text-xs text-muted">
                <span className="font-mono">{item.ticket_id}</span>
                <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString()}</time>
              </span>
            </button>)}
          </>}
    </div>
  </section>
}
