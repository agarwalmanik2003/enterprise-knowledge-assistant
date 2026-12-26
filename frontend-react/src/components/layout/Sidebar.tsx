import { BrainCircuit, BookOpen, Moon, PanelLeftClose, Plus, Sun, Ticket } from 'lucide-react'
import { ConversationList, type HistoryProps } from './ConversationList'
import type { Session } from '../../types'

export type Panel = 'knowledge' | 'settings'
interface Props {
  name: string
  session?: Session
  history: HistoryProps
  onTickets: () => void
  tickets: boolean
  onChat: () => void
  onPanel: (panel: Panel) => void
  onCollapse: () => void
  dark: boolean
  toggle: () => void
}

export function Sidebar({ name, session, history, onTickets, tickets, onChat, onPanel, onCollapse, dark, toggle }: Props) {
  return (
    <aside className="sidebar">
      <div className="brand flex items-center">
        <BrainCircuit size={26} className="accent" aria-hidden />
        <span className="truncate">{name.toLowerCase()}.</span>
        <button className="icon ml-auto" onClick={onCollapse} aria-label="Close sidebar"><PanelLeftClose size={18} /></button>
      </div>
      <button className="row primary" onClick={onChat}><Plus size={19} />New chat</button>
      <nav aria-label="Workspace">
        <button className="row" onClick={() => onPanel('knowledge')}><BookOpen size={18} />Knowledge base</button>
        <button className="row" aria-current={tickets ? 'page' : undefined} onClick={onTickets}><Ticket size={18} />My Tickets</button>
      </nav>
      <ConversationList key={session?.session_id} history={history} />
      <div className="profile flex items-center gap-3">
        <span className="avatar">{session?.display_name[0] ?? '?'}</span>
        <button className="min-w-0 text-left" onClick={() => onPanel('settings')}>
          <strong>{session?.display_name ?? 'Choose profile'}</strong>
          <div className="text-sm text-muted">{session ? 'Demo session' : 'Session on first send'}</div>
        </button>
        <button className="icon ml-auto" onClick={toggle} aria-label={dark ? 'Light theme' : 'Dark theme'}>
          {dark ? <Sun size={18} /> : <Moon size={18} />}
        </button>
      </div>
    </aside>
  )
}
