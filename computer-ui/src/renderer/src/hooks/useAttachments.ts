import { useCallback, useEffect, useRef, useState } from 'react'
import { uploadPicture } from '../api'
import type { Attachment } from '../types'

const MAX_FILES = 20

/** Files for the next task: chosen, dropped anywhere on the window, or pasted. */
export function useAttachments(enabled: boolean, onProblem: (message: string) => void) {
  const [files, setFiles] = useState<Attachment[]>([])
  const [dragging, setDragging] = useState(false)

  const add = useCallback(
    async (picked: File[]) => {
      const found: Attachment[] = []
      for (const file of picked) {
        const path = window.windowAPI.pathForFile(file)
        try {
          // A pasted picture has no file yet, so the backend keeps one
          if (path) found.push({ path, name: file.name })
          else if (file.type.startsWith('image/')) found.push(await uploadPicture(file))
        } catch (e) {
          onProblem(e instanceof Error ? e.message : "Couldn't add that picture.")
        }
      }
      setFiles((prev) => {
        const fresh = found.filter((f) => !prev.some((p) => p.path === f.path))
        return [...prev, ...fresh].slice(0, MAX_FILES)
      })
    },
    [onProblem]
  )

  const remove = useCallback((path: string) => {
    setFiles((prev) => prev.filter((f) => f.path !== path))
  }, [])
  const clear = useCallback(() => setFiles([]), [])

  // The window takes drops everywhere; without this the page would open the file
  const latest = useRef({ enabled, add })
  useEffect(() => {
    latest.current = { enabled, add }
  })
  useEffect(() => {
    let inside = 0
    const hasFiles = (e: DragEvent): boolean => !!e.dataTransfer?.types.includes('Files')
    const onEnter = (e: DragEvent): void => {
      if (hasFiles(e) && ++inside === 1) setDragging(latest.current.enabled)
    }
    const onLeave = (e: DragEvent): void => {
      if (hasFiles(e) && --inside <= 0) {
        inside = 0
        setDragging(false)
      }
    }
    const onOver = (e: DragEvent): void => {
      if (!hasFiles(e)) return
      e.preventDefault()
      e.dataTransfer!.dropEffect = latest.current.enabled ? 'copy' : 'none'
    }
    const onDrop = (e: DragEvent): void => {
      if (!hasFiles(e)) return
      e.preventDefault()
      inside = 0
      setDragging(false)
      if (latest.current.enabled) void latest.current.add([...e.dataTransfer!.files])
    }
    window.addEventListener('dragenter', onEnter)
    window.addEventListener('dragleave', onLeave)
    window.addEventListener('dragover', onOver)
    window.addEventListener('drop', onDrop)
    return () => {
      window.removeEventListener('dragenter', onEnter)
      window.removeEventListener('dragleave', onLeave)
      window.removeEventListener('dragover', onOver)
      window.removeEventListener('drop', onDrop)
    }
  }, [])

  return { files, dragging: dragging && enabled, add, remove, clear }
}
