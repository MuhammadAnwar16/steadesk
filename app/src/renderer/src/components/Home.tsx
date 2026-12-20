import { useState, type ReactNode } from 'react'
import { ArrowRight, FolderSearch, Newspaper, NotebookPen, Sheet } from 'lucide-react'
import { getGreeting } from '../utils/greeting'
import { IS_MAC } from '../utils/platform'

const IDEAS = [
  { icon: FolderSearch, prompt: 'Find the 5 largest files in my Downloads folder' },
  {
    icon: NotebookPen,
    prompt: `Open ${IS_MAC ? 'Notes' : 'Notepad'} and write a short to-do list`
  },
  { icon: Newspaper, prompt: "Search the web for today's top tech news and summarize it" },
  { icon: Sheet, prompt: 'Open sales.xlsx on my Desktop and total column B' }
]

interface Props {
  /** Left out while a task can't be written yet */
  onPick?: (prompt: string) => void
  /** First-run guide, in place of the greeting */
  guide?: ReactNode
  /** Notices and the composer */
  children: ReactNode
}

/** New task: greeting, composer, and a few things to try. */
export default function Home({ onPick, guide, children }: Props) {
  const [greeting] = useState(() => getGreeting())
  return (
    <div className="home">
      <div className="home-column">
        <h1>{guide ? 'Welcome to Steadesk' : greeting}</h1>
        {guide}
        {children}
        {onPick && (
          <ul className="ideas" aria-label="Ideas to try">
            {IDEAS.map(({ icon: Icon, prompt }) => (
              <li key={prompt}>
                <button type="button" className="idea" onClick={() => onPick(prompt)}>
                  <Icon size={15} />
                  <span>{prompt}</span>
                  <ArrowRight size={14} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
