import { ArrowUpRight, BrainCircuit } from 'lucide-react'
import { suggestions } from '../../suggestions'

export function WelcomeScreen({ onChoose }: { onChoose: (question: string) => void }) {
  return (
    <section className="welcome" aria-labelledby="welcome-title">
      <div className="emblem"><BrainCircuit aria-hidden /></div>
      <h1 id="welcome-title">How can I help you today?</h1>
      <p>Explore your organization’s knowledge, policies and processes.</p>
      <div className="suggestions" role="group" aria-label="Suggested questions">
        {suggestions.map(({ id, label, icon: Icon, question }) => (
          <button key={id} className="suggestion" title={question} aria-label={label + ' — ' + question}
            onClick={() => onChoose(question)}>
            <Icon className="subject-icon" size={21} aria-hidden />
            <span className="min-w-0"><strong>{label}</strong><span>{question}</span></span>
            <ArrowUpRight className="suggest-arrow" size={16} aria-hidden />
          </button>
        ))}
      </div>
    </section>
  )
}
