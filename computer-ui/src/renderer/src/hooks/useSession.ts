import { useCallback, useEffect, useRef, useState } from 'react'
import {
  buildTaskPayload,
  deleteSession,
  fetchSession,
  fetchSessions,
  pauseTask,
  renameSession,
  respondToApproval,
  sendMessage,
  startTask,
  stopTask,
  watchTask
} from '../api'
import type { ApprovalDecision, ApprovalItem, Attachment, SessionMeta, Turn } from '../types'
import {
  applyUpdate,
  failTurn,
  isActive,
  newLiveTurn,
  patchApproval,
  turnsFromTranscript,
  type LiveTurn
} from '../utils/turn'

export interface StartOptions {
  model?: string
  trustMode: boolean
  budgetUsd: number | null
  planFirst?: boolean
  attachments?: Attachment[]
  /** Start a new chat instead of continuing the one on screen */
  fresh?: boolean
}

/** The chat on screen. `liveKey` links it to the live turn when that belongs to it. */
interface View {
  /** Changes when another chat is shown, not when this one continues */
  id: number
  sessionId: string | null
  turns: Turn[]
  liveKey: string | null
  loading: boolean
}

let viewIds = 0
const emptyView = (): View => ({
  id: ++viewIds,
  sessionId: null,
  turns: [],
  liveKey: null,
  loading: false
})
const message = (e: unknown, fallback: string): string =>
  e instanceof Error && e.message ? e.message : fallback

/**
 * Chats and the running task.
 *
 * Steadesk has one mouse and keyboard, so one task runs at a time. Its live turn
 * is kept apart from the chat on screen: you can open other chats while it works,
 * and come back to it without losing steps or a pending approval.
 */
export function useSession(onProblem: (message: string) => void) {
  const [sessions, setSessions] = useState<SessionMeta[]>([])
  const [view, setView] = useState<View>(emptyView)
  const [live, setLive] = useState<LiveTurn | null>(null)
  const unwatch = useRef<(() => void) | null>(null)
  /** Run whose stop was asked for before its task id was known */
  const stopEarly = useRef<string | null>(null)
  /** Ignores a slow chat load once another chat has been opened */
  const openSeq = useRef(0)

  const updateLive = useCallback((key: string, fn: (turn: LiveTurn) => LiveTurn) => {
    setLive((prev) => (prev?.key === key ? fn(prev) : prev))
  }, [])

  const refreshSessions = useCallback(async () => {
    try {
      setSessions(await fetchSessions())
    } catch {
      // Backend unreachable: keep the current list
    }
  }, [])

  useEffect(() => () => unwatch.current?.(), [])

  const start = useCallback(
    async (query: string, { fresh, attachments, ...options }: StartOptions) => {
      if (isActive(live)) return
      unwatch.current?.()
      openSeq.current++

      const base = fresh ? emptyView() : view
      const turn = newLiveTurn(query, base.sessionId, attachments)
      const { key } = turn
      const finished = live && live.key === base.liveKey ? [live] : []
      setView({ ...base, turns: [...base.turns, ...finished], liveKey: key, loading: false })
      setLive(turn)

      try {
        const ids = await startTask(
          buildTaskPayload(query, { ...options, attachments, sessionId: base.sessionId })
        )
        updateLive(key, (t) => ({
          ...t,
          taskId: ids.task_id,
          sessionId: ids.session_id,
          status: 'running'
        }))
        setView((v) => (v.liveKey === key ? { ...v, sessionId: ids.session_id } : v))
        void refreshSessions()
        if (stopEarly.current === key) void stopTask(ids.task_id).catch(() => {})

        unwatch.current = watchTask(
          ids.task_id,
          (update) => {
            updateLive(key, (t) => applyUpdate(t, update))
            if (update.status === 'done' || update.status === 'failed') void refreshSessions()
          },
          (error) => updateLive(key, (t) => failTurn(t, error))
        )
      } catch (e) {
        updateLive(key, (t) => failTurn(t, message(e, "Couldn't start the task.")))
      }
    },
    [live, view, updateLive, refreshSessions]
  )

  const stop = useCallback(async () => {
    if (!live || !isActive(live) || live.stopping) return
    updateLive(live.key, (t) => ({ ...t, stopping: true }))
    if (!live.taskId) {
      stopEarly.current = live.key
      return
    }
    try {
      await stopTask(live.taskId)
    } catch {
      updateLive(live.key, (t) => ({ ...t, stopping: false }))
      onProblem("Couldn't stop the task. Try again.")
    }
  }, [live, updateLive, onProblem])

  const togglePause = useCallback(async () => {
    if (!live?.taskId || !isActive(live) || live.stopping) return
    try {
      // The backend's 'paused' frame changes the screen
      await pauseTask(live.taskId, !live.paused)
    } catch {
      onProblem(`Couldn't ${live.paused ? 'resume' : 'pause'} the task. Try again.`)
    }
  }, [live, onProblem])

  /** False when the task had finished before it could read the message. */
  const tell = useCallback(
    async (text: string): Promise<boolean> => {
      if (!live?.taskId) return false
      try {
        // The backend's 'message' frame puts it on the screen
        return await sendMessage(live.taskId, text)
      } catch (e) {
        onProblem(message(e, "Couldn't send your message."))
        return false
      }
    },
    [live, onProblem]
  )

  const respondApproval = useCallback(
    async (approvalId: string, decision: ApprovalDecision, text?: string) => {
      if (!live?.taskId) return
      const patch = (fn: (a: ApprovalItem) => ApprovalItem): void =>
        updateLive(live.key, (t) => patchApproval(t, approvalId, fn))
      patch((a) => ({ ...a, submitting: true, submitError: undefined }))
      try {
        const outcome = await respondToApproval(live.taskId, approvalId, decision, text)
        // On 'already-resolved' the buttons stay disabled until the resolved frame lands.
        if (outcome === 'already-resolved') return
        const settled = outcome === 'ok' ? decision : 'expired'
        patch((a) => (a.decision ? a : { ...a, decision: settled, submitting: false }))
      } catch (e) {
        patch((a) => ({
          ...a,
          submitting: false,
          submitError: message(e, "Couldn't send your answer.")
        }))
      }
    },
    [live, updateLive]
  )

  const reset = useCallback(() => {
    openSeq.current++
    setView(emptyView())
  }, [])

  const openSession = useCallback(
    async (id: string) => {
      const seq = ++openSeq.current
      const running = live && isActive(live) && live.sessionId === id ? live : null
      const next = { ...emptyView(), sessionId: id, liveKey: running?.key ?? null }
      setView({ ...next, loading: true })
      try {
        const turns = turnsFromTranscript((await fetchSession(id)).transcript)
        if (seq !== openSeq.current) return
        // The running task's own question is already in the transcript
        if (running) turns.pop()
        setView({ ...next, turns })
      } catch {
        if (seq !== openSeq.current) return
        setView(emptyView())
        onProblem("Couldn't open that chat.")
      }
    },
    [live, onProblem]
  )

  const removeSession = useCallback(
    async (id: string) => {
      try {
        await deleteSession(id)
      } catch {
        onProblem("Couldn't delete the chat.")
        return
      }
      setSessions((prev) => prev.filter((s) => s.id !== id))
      if (view.sessionId === id) reset()
    },
    [view.sessionId, reset, onProblem]
  )

  const rename = useCallback(
    async (id: string, title: string) => {
      const before = sessions.find((s) => s.id === id)?.title
      const set = (t: string): void =>
        setSessions((prev) => prev.map((s) => (s.id === id ? { ...s, title: t } : s)))
      set(title)
      try {
        await renameSession(id, title)
      } catch {
        if (before !== undefined) set(before)
        onProblem("Couldn't rename the chat.")
      }
    },
    [sessions, onProblem]
  )

  return {
    sessions,
    refreshSessions,
    /** The running or last-run task, whichever chat it belongs to */
    live,
    view,
    /** The live turn, only when it belongs to the chat on screen */
    current: live && live.key === view.liveKey ? live : null,
    start,
    stop,
    togglePause,
    tell,
    respondApproval,
    reset,
    openSession,
    removeSession,
    rename
  }
}
