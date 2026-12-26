import { useState } from 'react'
import { Ellipsis, History, Pencil, Search, Trash2, X } from 'lucide-react'
import type { Conversation } from '../../types'

export interface HistoryProps {
  entries: Conversation[]
  active?: string
  checking?: boolean
  historyError?: boolean
  onRetry: () => void
  onSelect: (id: string) => void
  onRename: (id: string, title: string) => void
  onRemove: (id: string) => void
}

function groupLabel(timestamp: number) {
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  if (timestamp >= today.getTime()) return 'Today'
  today.setDate(today.getDate() - 1)
  if (timestamp >= today.getTime()) return 'Yesterday'
  today.setDate(today.getDate() - 6)
  return timestamp >= today.getTime() ? 'Past week' : 'Earlier'
}

function Entry({ item, history }: {item: Conversation; history: HistoryProps}) {
  const [mode, setMode] = useState<'options' | 'rename' | 'remove'>()
  const [draft, setDraft] = useState('')
  const close = () => setMode(undefined)
  return <div className="history-item" onKeyDown={e => {
    if (mode && e.key === 'Escape') {
      e.preventDefault()
      close()
      e.currentTarget.querySelector<HTMLButtonElement>('.icon')?.focus()
    }
  }} onBlur={e => {
    if (mode === 'options' && !e.currentTarget.contains(e.relatedTarget)) close()
  }}>
    <div className="history-row" data-selected={history.active === item.id}>
      <button className="truncate" onClick={() => { close(); history.onSelect(item.id) }}
        aria-current={history.active === item.id ? 'page' : undefined} title={item.title}>
        {item.title}
      </button>
      <button className="icon" aria-label={'Options for ' + item.title} aria-expanded={!!mode}
        onClick={() => setMode(mode ? undefined : 'options')}><Ellipsis size={17} /></button>
    </div>
    {mode === 'options' && <div className="history-actions" role="group" aria-label="Conversation options">
      <button onClick={() => { setDraft(item.title); setMode('rename') }}><Pencil size={14} />Rename</button>
      <button onClick={() => setMode('remove')}><Trash2 size={14} />Remove</button>
    </div>}
    {mode === 'rename' && <form className="history-edit" onSubmit={e => {
      e.preventDefault()
      if (draft.trim()) { history.onRename(item.id, draft); close() }
    }}>
      <input autoFocus value={draft} maxLength={100} aria-label="Conversation title" onChange={e => setDraft(e.target.value)} />
      <button className="small" disabled={!draft.trim()}>Save</button>
      <button type="button" className="small" onClick={close}>Cancel</button>
    </form>}
    {mode === 'remove' && <div className="history-edit">
      <p>Remove from this tab? The conversation stays on the server.</p>
      <button className="small" onClick={() => { close(); history.onRemove(item.id) }}>Remove here</button>
      <button className="small" onClick={close}>Cancel</button>
    </div>}
  </div>
}

export function ConversationList({ history }: {history: HistoryProps}) {
  const [query, setQuery] = useState('')
  const term = query.trim().toLowerCase()
  const groups = new Map<string, Conversation[]>()
  for (const entry of history.entries) {
    if (!entry.title.toLowerCase().includes(term) && !entry.question?.toLowerCase().includes(term)) continue
    const label = groupLabel(entry.updatedAt)
    if (!groups.has(label)) groups.set(label, [])
    groups.get(label)!.push(entry)
  }
  return <div className="recent">
    <div className="history-search">
      <Search size={16} />
      <input aria-label="Search chats" placeholder="Search chats" value={query} onChange={e => setQuery(e.target.value)} />
      {query && <button className="icon" onClick={() => setQuery('')} aria-label="Clear search"><X size={15} /></button>}
    </div>
    {[...groups].map(([label, items]) => <section key={label}>
      <h2>{label}</h2>
      {items.map(item => <Entry key={item.id} item={item} history={history} />)}
    </section>)}
    {history.checking ? <div role="status" aria-label="Checking saved chats" className="skeleton" /> :
      history.historyError ? <button className="small mt-3" onClick={history.onRetry}>Retry loading chats</button> :
      !groups.size && <p className="p-3 text-sm text-muted" role="status">{term ? 'No matching chats' : 'No saved chats yet'}</p>}
    <p className="flex items-center gap-2 px-3 pt-4 text-xs text-muted"><History size={13} />History in this tab</p>
  </div>
}
