import { useLayoutEffect, type RefObject } from 'react'
import { ArrowUp, LoaderCircle, ShieldCheck } from 'lucide-react'

const limit = 2000
interface Props {
  input: RefObject<HTMLTextAreaElement | null>
  text: string
  onChange: (text: string) => void
  onSubmit: (text: string) => void
  loading?: boolean
  disabled?: boolean
}

export function Composer({ input, text, onChange, onSubmit, loading, disabled }: Props) {
  const blocked = loading || disabled || !text.trim() || text.length > limit
  useLayoutEffect(() => {
    const field = input.current
    if (!field) return
    function resize() {
      if (!field) return
      field.style.height = 'auto'
      field.style.height = field.scrollHeight + 'px'
    }
    resize()
    window.addEventListener('resize', resize)
    return () => window.removeEventListener('resize', resize)
  }, [input, text])

  return (
    <footer className="composer-area">
      <form className="composer" aria-label="Question composer" onSubmit={event => {
        event.preventDefault()
        if (!blocked) onSubmit(text.trim())
      }}>
        <textarea ref={input} rows={1} aria-label="Message" value={text}
          onChange={event => onChange(event.target.value)} disabled={disabled || loading}
          aria-describedby="draft-help" maxLength={limit}
          placeholder="Ask anything about your organization…"
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              if (!event.repeat) event.currentTarget.form?.requestSubmit()
            }
          }} />
        <div className="flex items-center gap-2">
          <span className="flex items-center gap-2 text-muted text-sm"><ShieldCheck size={16} className="accent" aria-hidden />Knowledge base search</span>
          <span className="ml-auto text-xs text-muted tabular-nums" aria-live="polite">
            {text.length > 1700 && (limit - text.length) + ' left'}
          </span>
          <button disabled={blocked} className="send" aria-label="Send question" title="Send question">
            {loading ? <LoaderCircle className="motion-safe:animate-spin" size={18} /> : <ArrowUp size={19} />}
          </button>
        </div>
      </form>
      <p id="draft-help">Always verify important decisions against company policies.
        <span className="sr-only"> Enter sends your question. Shift and Enter insert a line break.</span>
      </p>
    </footer>
  )
}
