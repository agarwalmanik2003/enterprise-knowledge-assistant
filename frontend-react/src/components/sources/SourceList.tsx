import { BookOpen, ExternalLink } from 'lucide-react'
import type { Citation } from '../../types'

export function SourceCard({ source }: { source: Citation }) {
  return (
    <div className="source">
      <BookOpen size={17} className="accent" />
      <div>
        <strong>{source.title}</strong>
        {source.heading_path.length > 0 && <p className="text-muted text-xs">{source.heading_path.join(" › ")}</p>}
        <p className="text-muted text-xs">{source.document_id} · Lines {source.line_start}–{source.line_end}</p>
      </div>
      {/^https:\/\//i.test(source.source_url) && (
        <a className="icon ml-auto" href={source.source_url} target="_blank" rel="noopener noreferrer"
          aria-label={'Open source ' + source.title}><ExternalLink size={16} /></a>
      )}
    </div>
  )
}

export function SourceList({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null
  return <details className="text-sm">
    <summary className="accent cursor-pointer">Sources ({citations.length})</summary>
    {citations.map(c => <SourceCard source={c} key={c.source_id} />)}
  </details>
}
