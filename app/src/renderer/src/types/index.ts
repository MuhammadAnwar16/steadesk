export type TaskStatus = 'idle' | 'queued' | 'running' | 'done' | 'failed'

export interface AgentAction {
  name: string
  params: Record<string, unknown>
}

export interface AgentStep {
  id: string
  stepNumber: number
  thought?: string
  action?: AgentAction
  observation?: string
  isError?: boolean
  /** Saved screen for this step (file name under /api/sessions/:id/frames/), or null for text-only tools */
  frame?: string | null
}

/** Token + dollar accounting for one task (`usage` WebSocket frame, `done` frame, transcript result/error). */
export interface TaskUsage {
  model?: string | null
  llm_calls: number
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  total_tokens: number
  /** 0..1, or null when nothing was sent */
  cache_hit_rate?: number | null
  /** null when the model's price is unknown */
  cost_usd: number | null
  /** Some rates were derived rather than published */
  cost_estimated?: boolean
  budget_usd?: number | null
}

/** Running totals for a session (GET /api/sessions entries). */
export interface SessionUsage {
  total_tokens: number
  cost_usd: number
  tasks: number
  /** A model with no known price was used, so cost_usd undercounts */
  cost_partial?: boolean
}

export interface Attachment {
  path: string
  name: string
}

/** Something you wrote while the task was running. */
export interface TurnMessage {
  text: string
  /** Number of steps taken when it was sent */
  stepIndex: number
}

/** One file an action touches. With `after`, the text it will hold. */
export interface FileChange {
  path: string
  to?: string
  note?: string
  before?: string | null
  after?: string
}

export type ApprovalDecision = 'approve' | 'deny' | 'always'
export type ApprovalOutcome = ApprovalDecision | 'expired'

/** Payload of an `approval_request` WebSocket frame. */
export interface ApprovalRequest {
  id: string
  tool: string
  summary: string
  args?: Record<string, unknown>
  reason?: string
  tier?: string
  changes?: FileChange[]
  /** False when "always allow" would have nothing to remember */
  can_always?: boolean
}

/** An approval as tracked in the UI. Chats opened later only have the answer. */
export interface ApprovalItem extends ApprovalRequest {
  /** Number of steps in the turn when the request arrived — positions the card in the feed */
  stepIndex: number
  /** Set once resolved */
  decision?: ApprovalOutcome
  /** POST in flight (or 409'd and waiting for the resolved frame) */
  submitting?: boolean
  /** Last POST failure, shown on the card */
  submitError?: string
}

export interface Turn {
  query: string
  taskId?: string | null
  attachments?: Attachment[]
  messages?: TurnMessage[]
  steps: AgentStep[]
  result?: string
  error?: string
  /** Final token / cost accounting for this task (may be missing on older transcripts) */
  usage?: TaskUsage | null
  /** Requests for this turn, with your answers */
  approvals?: ApprovalItem[]
}

export interface SessionMeta {
  id: string
  title: string
  created_at: string
  updated_at: string
  status: string
  model?: string
  preview?: string
  usage?: SessionUsage | null
}
