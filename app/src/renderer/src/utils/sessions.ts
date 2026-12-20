import type { SessionMeta } from '../types'
import { formatTokens, formatUsd } from './usage'

export interface SessionGroup {
  label: string
  sessions: SessionMeta[]
}

/** Newest first, under "Today", "Yesterday", "Last 7 days" and "Older"; filtered by title or by chats found by their text. */
export function groupSessions(
  sessions: SessionMeta[],
  search = '',
  now = new Date(),
  found?: { has: (id: string) => boolean }
): SessionGroup[] {
  const midnight = (daysAgo: number): number =>
    new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysAgo).getTime()
  const groups = [
    { label: 'Today', from: midnight(0), sessions: [] as SessionMeta[] },
    { label: 'Yesterday', from: midnight(1), sessions: [] as SessionMeta[] },
    { label: 'Last 7 days', from: midnight(7), sessions: [] as SessionMeta[] },
    { label: 'Older', from: -Infinity, sessions: [] as SessionMeta[] }
  ]
  const needle = search.trim().toLowerCase()
  const time = (s: SessionMeta): number => new Date(s.updated_at).getTime() || 0

  for (const s of [...sessions].sort((a, b) => time(b) - time(a))) {
    if (needle && !s.title.toLowerCase().includes(needle) && !found?.has(s.id)) continue
    groups.find((g) => time(s) >= g.from)?.sessions.push(s)
  }
  return groups
    .filter((g) => g.sessions.length > 0)
    .map(({ label, sessions }) => ({ label, sessions }))
}

/** Total cost of a chat ("$0.12"; "+" when a model without a known price was used). */
export function sessionCost({ usage }: SessionMeta): string | null {
  if (!usage?.cost_usd || usage.cost_usd <= 0) return null
  return `${formatUsd(usage.cost_usd)}${usage.cost_partial ? '+' : ''}`
}

export function sessionTooltip(session: SessionMeta): string {
  const u = session.usage
  if (!u?.tasks) return session.title
  const cost = u.cost_usd > 0 ? formatUsd(u.cost_usd) : null
  const parts = [
    `${u.tasks} task${u.tasks === 1 ? '' : 's'}`,
    `${formatTokens(u.total_tokens)} tokens`
  ]
  if (cost) parts.push(u.cost_partial ? `${cost} + unpriced usage` : cost)
  return `${session.title}\n${parts.join(' · ')}`
}
