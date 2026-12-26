import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, RefreshCw, X } from 'lucide-react'
import { suggestions } from '../../suggestions'
import { health } from '../../services/apiClient'
import type { Panel } from './Sidebar'
import { profiles, type Profile, type Session } from '../../types'

const titles = { knowledge: 'Knowledge base', settings: 'Workspace settings' }

function BackendStatus() {
  const [status, setStatus] = useState('Check connection')
  async function check() {
    setStatus('Checking…')
    try {
      setStatus(await health() === 'ok' ? 'Backend reachable' : 'Backend reachable · degraded')
    } catch {
      setStatus('Backend unavailable')
    }
  }

  return <button className="small" onClick={check} disabled={status === 'Checking…'}>
    <RefreshCw size={15} /><span aria-live="polite">{status}</span>
  </button>
}

export function WorkspacePanel({ panel, session, profile, onProfile, onClose, onChoose }: {
  panel: Panel; session?: Session; profile: Profile; onProfile: (profile: Profile) => void
  onClose: () => void; onChoose: (text: string) => void
}) {
  const box = useRef<HTMLDialogElement>(null)
  const [choice, setChoice] = useState(profile)
  useEffect(() => {
    const modal = box.current!
    modal.showModal()
    return () => modal.close()
  }, [])
  return <dialog className="panel" aria-label={titles[panel]} ref={box} onCancel={onClose}
    onClick={e => { if (e.target === e.currentTarget) onClose() }}>
    <div className="p-6">
      <div className="mb-4 flex items-center gap-2">
        <h2 className="text-lg font-semibold">{titles[panel]}</h2>
        <button className="icon ml-auto" aria-label="Close" onClick={onClose}><X size={18} /></button>
      </div>
      {panel === 'knowledge' && <>
        <p className="mb-4 text-sm text-muted">Choose a sample question from each department. Access is controlled by the server.</p>
        {suggestions.map(item => <button key={item.id} className="row" onClick={() => onChoose(item.question)}>
          <item.icon className="accent" size={18} />
          <span><strong>{item.label}</strong><span className="block text-sm text-muted">{item.question}</span></span>
          <ArrowUpRight size={15} className="ml-auto" />
        </button>)}
      </>}
      {panel === 'settings' && <div className="grid justify-items-start gap-4 text-sm">
        <label className="grid gap-2">Demo profile
          <select className="small bg-page" value={choice} onChange={e => setChoice(e.target.value as Profile)}>
            {Object.entries(profiles).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <p>{session ? 'Connected as ' + session.display_name + '. ' : ''}
          FastAPI assigns permissions on first send. Resetting clears this tab’s saved chat list and session.</p>
        <button className="small" disabled={!session && profile === choice} onClick={() => onProfile(choice)}>
          {session ? 'Reset session' : 'Apply profile'}
        </button>
        <p className="text-muted">Check FastAPI and database readiness. This does not test the model.</p>
        <BackendStatus />
      </div>}
    </div>
  </dialog>
}
