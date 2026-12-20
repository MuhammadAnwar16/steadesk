import { useCallback, useEffect, useState } from 'react'
import {
  addSavedTask,
  changeSavedTask,
  fetchSavedTasks,
  removeSavedTask,
  settleSavedTask,
  type SavedTask,
  type SavedTaskInput
} from '../api'
import { dueTask } from '../utils/schedule'

const CHECK_MS = 20_000
/** Time to say no before a scheduled task takes the mouse. */
export const COUNTDOWN_S = 20

/**
 * Saved tasks, and the one that is about to start on its schedule. Steadesk only
 * runs them while it is open; one that comes due too late is marked as missed.
 */
export function useSavedTasks(
  ready: boolean,
  /** Nothing else is running and a task could start */
  idle: boolean,
  onStart: (task: SavedTask) => void
) {
  const [tasks, setTasks] = useState<SavedTask[]>([])
  const [starting, setStarting] = useState<{ task: SavedTask; seconds: number } | null>(null)

  const replace = (task: SavedTask): void =>
    setTasks((prev) => prev.map((t) => (t.id === task.id ? task : t)))

  const settle = useCallback(async (task: SavedTask, outcome: 'started' | 'missed' | 'skipped') => {
    replace(await settleSavedTask(task.id, outcome))
  }, [])

  useEffect(() => {
    if (!ready) return
    let current = true
    const check = async (): Promise<void> => {
      try {
        const list = await fetchSavedTasks()
        if (!current) return
        setTasks(list)
        const due = dueTask(list, Date.now())
        if (due?.late) {
          setStarting(null)
          await settle(due.task, 'missed')
        } else if (due && idle)
          setStarting((prev) => prev ?? { task: due.task, seconds: COUNTDOWN_S })
      } catch {
        // Tried again at the next check
      }
    }
    void check()
    const id = setInterval(() => void check(), CHECK_MS)
    return () => {
      current = false
      clearInterval(id)
    }
  }, [ready, idle, settle])

  const run = useCallback(
    (task: SavedTask) => {
      setStarting(null)
      onStart(task)
      void settle(task, 'started').catch(() => {})
    },
    [onStart, settle]
  )

  const skip = useCallback(
    (task: SavedTask) => {
      setStarting(null)
      void settle(task, 'skipped').catch(() => {})
    },
    [settle]
  )

  // Counts down; holds while something else keeps Steadesk busy
  useEffect(() => {
    if (!starting || !idle) return
    const id = setTimeout(() => {
      if (starting.seconds <= 1) run(starting.task)
      else setStarting({ ...starting, seconds: starting.seconds - 1 })
    }, 1000)
    return () => clearTimeout(id)
  }, [starting, idle, run])

  return {
    tasks,
    starting,
    run,
    skip,
    save: async (input: SavedTaskInput, id?: string): Promise<void> => {
      if (id) replace(await changeSavedTask(id, input))
      else {
        const task = await addSavedTask(input)
        setTasks((prev) => [...prev, task])
      }
    },
    remove: async (id: string): Promise<void> => {
      await removeSavedTask(id)
      setTasks((prev) => prev.filter((t) => t.id !== id))
    }
  }
}
