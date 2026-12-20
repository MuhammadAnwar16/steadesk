import { Check } from 'lucide-react'
import { IS_MAC, shortcut } from '../utils/platform'

const PRACTICE =
  'Look at my screen and tell me which apps are open. Don’t click, type or change anything.'

export type GuideStep = 'model' | 'permissions' | 'practice'

interface Props {
  /** The step to do now; the ones before it are done */
  step: GuideStep
  /** Permissions were left for later */
  permissionsMissing: boolean
  onPractice: (prompt: string) => void
  onClose: () => void
}

/** First run: where you are in the setup, and how to stay in charge. The step itself is below it. */
export default function Welcome({ step, permissionsMissing, onPractice, onClose }: Props) {
  const steps: { id: GuideStep; label: string }[] = [
    { id: 'model', label: 'Connect an AI model' },
    ...(IS_MAC ? [{ id: 'permissions', label: 'Allow screen and mouse' } as const] : []),
    { id: 'practice', label: 'Try a safe task' }
  ]
  const at = steps.findIndex((s) => s.id === step)
  const done = (i: number): boolean =>
    i < at && !(permissionsMissing && steps[i].id === 'permissions')
  return (
    <section className="guide" aria-label="Getting started">
      <ol>
        {steps.map((s, i) => (
          <li key={s.id} aria-current={i === at ? 'step' : undefined}>
            <span aria-hidden>{done(i) ? <Check size={12} strokeWidth={3} /> : i + 1}</span>
            {s.label}
            {done(i) && <span className="sr-only">(done)</span>}
          </li>
        ))}
      </ol>
      {step === 'practice' && (
        <div className="guide-practice">
          <p>
            Start with a task that only looks. Steadesk asks before it changes, sends or deletes
            anything. To take over, move your mouse; to stop it from any app, press{' '}
            <kbd>{shortcut('mod+shift+.')}</kbd>.
          </p>
          <div className="row">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onPractice(PRACTICE)}
            >
              Fill in the safe task
            </button>
            <button type="button" className="btn btn-quiet" onClick={onClose}>
              Skip
            </button>
          </div>
        </div>
      )}
    </section>
  )
}
