import { useEffect, useRef, useState } from 'react'
import { Menu, Moon, RefreshCw, PanelLeftOpen, Settings, Sun } from 'lucide-react'
import { Sidebar, type Panel } from './components/layout/Sidebar'
import { WorkspacePanel } from './components/layout/WorkspacePanel'
import { WelcomeScreen } from './components/chat/WelcomeScreen'
import { ChatMessages } from './components/chat/ChatMessages'
import { Composer } from './components/chat/Composer'
import { TicketsPage } from './components/tickets/TicketsPage'
import { useChat } from './useChat'
import { profiles, type Profile } from './types'

function initialTheme() {
  const saved = localStorage.getItem('nexus-theme')
  return saved ? saved === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
}

export default function App({ name }: { name: string }) {
  const [dark, setDark] = useState(initialTheme)
  const [expanded, setExpanded] = useState(true)
  const [panel, setPanel] = useState<Panel>()
  const chat = useChat()
  const [tickets, setTickets] = useState(false)
  const title = chat.entries.find(entry => entry.id === chat.workflowId)?.title ?? chat.view?.question ?? chat.pending?.question
  const active = Boolean(title || chat.workflowId)
  const [text, setText] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const drawer = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const desktop = matchMedia('(min-width: 900px)')
    function closeDrawer() { if (desktop.matches) drawer.current?.close() }
    desktop.addEventListener('change', closeDrawer)
    return () => desktop.removeEventListener('change', closeDrawer)
  }, [])

  useEffect(() => {
    if (chat.workflowId || chat.error?.status === 401) setText('')
  }, [chat.workflowId, chat.error])

  function toggle() {
    localStorage.setItem('nexus-theme', dark ? 'light' : 'dark')
    setDark(!dark)
  }

  function newChat(draft = '', profile?: Profile) {
    drawer.current?.close()
    setPanel(undefined)
    setTickets(false)
    chat.reset(profile)
    setText(draft)
    requestAnimationFrame(() => input.current?.focus())
  }

  const sidebar = {
    name, session: chat.session, dark, toggle, onChat: () => newChat(), tickets,
    onTickets: () => { drawer.current?.close(); setTickets(true) },
    history: {
      entries: chat.entries, active: tickets ? undefined : chat.workflowId,
      checking: chat.checking, historyError: chat.historyError, onRetry: chat.checkHistory,
      onSelect: (id: string) => {
        drawer.current?.close()
        setTickets(false)
        setText('')
        chat.selectChat(id)
      },
      onRename: chat.rename,
      onRemove: (id: string) => {
        if (chat.workflowId === id) setText('')
        chat.remove(id)
      },
    },
    onPanel: (view: Panel) => {
      drawer.current?.close()
      setPanel(view)
    },
  }

  return (
    <div data-theme={dark ? 'dark' : 'light'} className="flex h-dvh overflow-hidden bg-page text-ink">
      {expanded && <div className="desktop-rail">
        <Sidebar {...sidebar} onCollapse={() => setExpanded(false)} />
      </div>}
      <dialog ref={drawer} aria-label="Navigation" className="drawer"
        onClick={e => { if (e.target === e.currentTarget) drawer.current?.close() }}>
        <Sidebar {...sidebar} onCollapse={() => drawer.current?.close()} />
      </dialog>
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="toolbar">
          <button className="icon mobile-menu" onClick={() => drawer.current?.showModal()} aria-label="Open navigation"><Menu size={20} /></button>
          {!expanded && <button className="icon expand" onClick={() => setExpanded(true)} aria-label="Open sidebar"><PanelLeftOpen size={19} /></button>}
          <h2 className="truncate">{(!tickets && title) || <>
            <span className="long-title">Enterprise workspace</span>
            <span className="short-title">{name}</span>
          </>}</h2>
          <div className="ml-auto flex shrink-0 items-center">
            {!tickets && chat.workflowId && <button className="icon" disabled={!!chat.busy || !!chat.wait}
              title="Refresh workflow" aria-label="Refresh workflow" onClick={chat.refresh}><RefreshCw size={17} /></button>}
            <button className="badge" onClick={() => setPanel('settings')}>
              {chat.session?.display_name ?? profiles[chat.profile]}
            </button>
          </div>
          <button className="icon" onClick={toggle} aria-label={'Use ' + (dark ? 'light' : 'dark') + ' theme'}>
            {dark ? <Sun size={19} /> : <Moon size={19} />}
          </button>
          <button className="icon" aria-label="Settings" onClick={() => setPanel('settings')}><Settings size={19} /></button>
        </header>
        {tickets && <TicketsPage key={chat.session?.session_id} session={chat.session}
          expire={session => { chat.expire(session); setTickets(false); setText('') }} back={() => setTickets(false)} />}
        <div className={tickets ? 'hidden' : 'contents'}>
        {active || chat.error ? <ChatMessages chat={chat} name={name} /> :
          <div className="welcome-scroll">
            <div className="content my-auto"><WelcomeScreen onChoose={newChat} /></div>
          </div>}
        {active && (!chat.busy || !!chat.workflowId) ? <footer className="composer-area flex justify-center">
          <button className="small" onClick={() => newChat()}>Ask another question</button>
        </footer> : <>
          {chat.wait > 0 && <p className="text-center text-sm text-muted">Please wait {chat.wait}s before sending.</p>}
          <Composer input={input} text={chat.busy ? '' : text} onChange={setText} loading={!!chat.busy}
            disabled={!!chat.wait} onSubmit={value => void chat.send(value)} />
        </>}
        </div>
      </main>
      {panel && <WorkspacePanel panel={panel} session={chat.session} profile={chat.profile}
        onProfile={profile => newChat('', profile)} onChoose={newChat} onClose={() => setPanel(undefined)} />}
    </div>
  )
}
