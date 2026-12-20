import Dialog from './Dialog'

interface Props {
  title: string
  body: string
  action: string
  onConfirm: () => void
  onClose: () => void
}

/** Asks before something that can't be undone. Cancel has the focus. */
export default function ConfirmDialog({ title, body, action, onConfirm, onClose }: Props) {
  return (
    <Dialog label={title} onClose={onClose}>
      <div className="dialog-body">
        <h2>{title}</h2>
        <p>{body}</p>
      </div>
      <div className="dialog-actions">
        <button type="button" className="btn btn-secondary" onClick={onClose}>
          Cancel
        </button>
        <button
          type="button"
          className="btn btn-danger"
          onClick={() => {
            onClose()
            onConfirm()
          }}
        >
          {action}
        </button>
      </div>
    </Dialog>
  )
}
