import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { CalendarClock, PanelLeft, Pause, X } from 'lucide-react'
import { fetchModels, NoModelsError, type ModelOption, type SavedTask } from './api'
import ActivityPage from './components/ActivityPage'
import BackendStatusCard from './components/BackendStatusCard'
import Composer from './components/Composer'
import ConfirmDialog from './components/ConfirmDialog'
import ConnectorsPage from './components/ConnectorsPage'
import Feed from './components/Feed'
import Home from './components/Home'
import KeySetup from './components/KeySetup'
import LiveView from './components/LiveView'
import PermissionsOnboarding from './components/PermissionsOnboarding'
import ReplayViewer from './components/ReplayViewer'
import SavedTasksPage, { SavedTaskEditor } from './components/SavedTasksPage'
import SettingsDialog from './components/SettingsDialog'
import Sidebar, { type Page } from './components/Sidebar'
import TaskOptions, { type ApprovalMode } from './components/TaskOptions'
import { UsageMeter } from './components/UsageDisplay'
import Welcome from './components/Welcome'
import WindowControls from './components/WindowControls'
import { ThemeProvider } from './context/ThemeContext'
import { notifyUnfocused, useAlerts } from './hooks/useAlerts'
import { useAttachments } from './hooks/useAttachments'
import { useBackend } from './hooks/useBackend'
import { usePermissions } from './hooks/usePermissions'
import { useSavedTasks } from './hooks/useSavedTasks'
import { useSession } from './hooks/useSession'
import type { SessionMeta } from './types'
import { IS_MAC, shortcut } from './utils/platform'
import { taskState } from './utils/taskState'
import { isActive, needsYou } from './utils/turn'
import { BUDGET_STORAGE_KEY, parseStoredBudget } from './utils/usage'

const MODEL_KEY = 'steadesk-model'
const SIDEBAR_KEY = 'steadesk-sidebar-open'
const PLAN_KEY = 'steadesk-plan-first'
const GUIDE_KEY = 'steadesk-guide-done'
const NOTIFY_KEY = 'steadesk-notifications'

const usualMode = (): ApprovalMode => (localStorage.getItem(PLAN_KEY) === 'true' ? 'plan' : 'ask')

export default function App() {
  const [problem, setProblem] = useState<string | null>(null)
  const session = useSession(setProblem)
  const backend = useBackend()
  const ready = backend.info?.status === 'ready'

  const [page, setPage] = useState<Page>('chat')
  const [draft, setDraft] = useState('')
  const [search, setSearch] = useState('')
  const [sidebarOpen, setSidebarOpen] = useState(
    () => localStorage.getItem(SIDEBAR_KEY) !== 'false'
  )
  const permissions = usePermissions(ready)
  const [guideDone, setGuideDone] = useState(() => localStorage.getItem(GUIDE_KEY) === 'true')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [savingTask, setSavingTask] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<SessionMeta | null>(null)
  const [replay, setReplay] = useState<{ turn: number; step: number } | null>(null)
  const composer = useRef<HTMLTextAreaElement>(null)
  const searchBox = useRef<HTMLInputElement>(null)

  // ── Task options ──
  const [models, setModels] = useState<ModelOption[]>([])
  const [noModels, setNoModels] = useState(false)
  const [model, setModel] = useState<string | undefined>()
  // 'auto' is for the next task only: every task starts out asking
  const [mode, setMode] = useState<ApprovalMode>(usualMode)
  const [notify, setNotify] = useState(() => localStorage.getItem(NOTIFY_KEY) !== 'false')
  const [budget, setBudget] = useState<number | null>(() =>
    parseStoredBudget(localStorage.getItem(BUDGET_STORAGE_KEY))
  )

  const { live, view, current, refreshSessions, start } = session
  const working = isActive(live)
  const workingHere = isActive(current)
  const empty = view.turns.length === 0 && !current && !view.loading
  const turns = current ? [...view.turns, current] : view.turns
  // Unless renamed, a chat's title is its first question cut to 50 characters
  const savedTitle = session.sessions.find((s) => s.id === view.sessionId)?.title
  const asked = turns[0]?.query ?? ''
  const title = savedTitle && !asked.startsWith(savedTitle) ? savedTitle : asked

  useAlerts(live, notify, () => {
    setPage('chat')
    if (live?.sessionId && !current) void session.openSession(live.sessionId)
  })

  const { phase, query: task, detail } = taskState(live)
  useEffect(() => {
    window.windowAPI.setTaskState({ phase, query: task, detail })
  }, [phase, task, detail])

  const loadModels = useCallback(
    () =>
      fetchModels().then(
        (data) => {
          const ids = data.models.map((m) => m.id)
          const stored = localStorage.getItem(MODEL_KEY)
          const fallback = ids.includes(data.default) ? data.default : ids[0]
          setNoModels(false)
          setModels(data.models)
          setModel(stored && ids.includes(stored) ? stored : fallback)
        },
        // Any other failure: hide the picker and let the backend choose
        (e: unknown) => setNoModels(e instanceof NoModelsError)
      ),
    []
  )

  // Runs on launch and after the backend was restarted
  useEffect(() => {
    if (!ready) return
    void refreshSessions()
    void loadModels()
  }, [ready, refreshSessions, loadModels])

  // Back from adding a key somewhere else
  useEffect(() => {
    if (!noModels) return
    const again = (): void => void loadModels()
    window.addEventListener('focus', again)
    return () => window.removeEventListener('focus', again)
  }, [noModels, loadModels])

  useEffect(() => {
    if (!problem) return
    const id = setTimeout(() => setProblem(null), 6000)
    return () => clearTimeout(id)
  }, [problem])

  // ── Actions ──
  const focusComposer = (): void => {
    requestAnimationFrame(() => composer.current?.focus())
  }
  const showSidebar = (open: boolean): void => {
    localStorage.setItem(SIDEBAR_KEY, String(open))
    setSidebarOpen(open)
  }
  const newTask = (): void => {
    setPage('chat')
    setReplay(null)
    session.reset()
    focusComposer()
  }
  const openChat = (id: string): void => {
    setPage('chat')
    setReplay(null)
    if (id !== view.sessionId) void session.openSession(id)
    focusComposer()
  }
  const useDraft = (text: string): void => {
    setDraft(text)
    focusComposer()
  }

  const blocked = !ready
    ? 'Steadesk is still starting'
    : noModels
      ? 'Add an API key first'
      : working
        ? 'Steadesk is working on another task'
        : undefined

  const attachments = useAttachments(page === 'chat' && !blocked, setProblem)

  const send = (query: string, fresh = false): void => {
    void session.start(query, {
      model,
      trustMode: mode === 'auto',
      planFirst: mode === 'plan',
      budgetUsd: budget,
      attachments: attachments.files,
      fresh
    })
    attachments.clear()
    closeGuide()
    setMode(usualMode)
  }
  const closeGuide = (): void => {
    localStorage.setItem(GUIDE_KEY, 'true')
    setGuideDone(true)
  }
  const guide = ready && !guideDone && !session.sessions.length && (
    <Welcome
      step={noModels ? 'model' : permissions.show ? 'permissions' : 'practice'}
      permissionsMissing={permissions.missing}
      onPractice={useDraft}
      onClose={closeGuide}
    />
  )
  const tell = async (text: string): Promise<void> => {
    if (await session.tell(text)) return
    // It finished first: the text is ready to send as a follow-up
    setDraft((now) => now || text)
  }

  const runSaved = useCallback(
    (task: SavedTask) => {
      setPage('chat')
      setReplay(null)
      // Scheduled or not, a saved task always asks first
      void start(task.query, { model, trustMode: false, budgetUsd: budget, fresh: true })
    },
    [start, model, budget]
  )
  const saved = useSavedTasks(ready, !blocked, runSaved)
  const soon = saved.starting?.task
  const missed = saved.tasks.filter((t) => t.missed)
  useEffect(() => {
    if (!soon || !notify) return
    notifyUnfocused('Steadesk is about to start a task', soon.title)
  }, [soon, notify])

  // Menu commands and quick entry arrive from long-lived listeners, so they go
  // through a ref that always has the latest state.
  const handlers = useRef<{ menu: (command: string) => void; ask: (query: string) => void }>(null)
  useLayoutEffect(() => {
    handlers.current = {
      menu: (command) => {
        if (command === 'stop') void session.stop()
        else if (command === 'pause') void session.togglePause()
        else if (document.querySelector('dialog[open]')) return
        else if (command === 'new-task') newTask()
        else if (command === 'settings') setSettingsOpen(true)
        else if (command === 'connectors') setPage('connectors')
        else if (command === 'toggle-sidebar') showSidebar(!sidebarOpen)
        else if (command === 'search') {
          showSidebar(true)
          requestAnimationFrame(() => searchBox.current?.select())
        }
      },
      ask: (query) => {
        setPage('chat')
        setReplay(null)
        if (!blocked) return send(query, true)
        // Can't start it now: keep the text and show why
        setDraft(query)
        void window.windowAPI.focusWindow()
      }
    }
  })
  useEffect(() => {
    const offMenu = window.windowAPI.onMenuCommand((c) => handlers.current?.menu(c))
    const offAsk = window.windowAPI.onSpotlightQuery((q) => handlers.current?.ask(q))
    return () => {
      offMenu()
      offAsk()
    }
  }, [])

  // ── Pieces shared by the home screen and a chat ──
  const composerCard = !ready ? (
    <BackendStatusCard info={backend.info} onRetry={backend.retry} />
  ) : noModels && !workingHere ? (
    <KeySetup
      onSaved={(warning) => {
        if (warning) setProblem(warning)
        void loadModels().then(focusComposer)
      }}
    />
  ) : (
    <Composer
      ref={composer}
      value={draft}
      onChange={setDraft}
      onSend={() => {
        if (workingHere) void tell(draft.trim())
        else send(draft.trim())
        setDraft('')
      }}
      files={workingHere ? undefined : attachments.files}
      onAddFiles={blocked ? undefined : (files) => void attachments.add(files)}
      onRemoveFile={attachments.remove}
      dropping={attachments.dragging}
      placeholder={
        empty
          ? 'Assign a task or ask anything'
          : workingHere
            ? 'Add something or correct it while Steadesk works'
            : 'Ask a follow-up'
      }
      blocked={
        !workingHere ? blocked : current?.taskId && !current.stopping ? undefined : 'One moment'
      }
      onStop={workingHere ? () => void session.stop() : undefined}
      onPause={workingHere && current?.taskId ? () => void session.togglePause() : undefined}
      paused={current?.paused}
      stopping={current?.stopping}
    >
      {workingHere ? (
        <div style={{ paddingLeft: 8 }}>
          <UsageMeter usage={current?.usage} budget={budget} />
        </div>
      ) : (
        <TaskOptions
          models={models}
          model={model}
          onModel={(id) => {
            localStorage.setItem(MODEL_KEY, id)
            setModel(id)
          }}
          mode={mode}
          onMode={(next) => {
            if (next !== 'auto') localStorage.setItem(PLAN_KEY, String(next === 'plan'))
            setMode(next)
          }}
          budget={budget}
          onBudget={(b) => {
            if (b) localStorage.setItem(BUDGET_STORAGE_KEY, String(b))
            else localStorage.removeItem(BUDGET_STORAGE_KEY)
            setBudget(b)
          }}
        />
      )}
    </Composer>
  )

  const notices = (
    <>
      {/* In the first-run guide the model comes first */}
      {!noModels && <PermissionsOnboarding state={permissions} />}
      {workingHere && current?.paused && !current.stopping && (
        <div className="notice" role="status" style={{ marginBottom: 10, alignItems: 'center' }}>
          <Pause size={15} style={{ margin: 0 }} />
          <div style={{ flex: 1 }}>
            <strong>Paused</strong>
            <p>
              {current.pauseReason
                ? `${current.pauseReason}, so Steadesk is waiting for you to finish.`
                : 'Steadesk waits before its next action.'}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => void session.togglePause()}
          >
            Resume
          </button>
        </div>
      )}
      {saved.starting && (
        <div className="notice" role="status" style={{ marginBottom: 10, alignItems: 'center' }}>
          <CalendarClock size={15} style={{ margin: 0 }} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <strong className="tabular">
              {blocked ? 'Waiting to start' : `Starting in ${saved.starting.seconds} s`}
            </strong>
            <p className="truncate">{saved.starting.task.title}</p>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => saved.skip(saved.starting!.task)}
          >
            Skip
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={!!blocked}
            onClick={() => saved.run(saved.starting!.task)}
          >
            Start now
          </button>
        </div>
      )}
      {empty &&
        missed.map((task) => (
          <div key={task.id} className="notice" style={{ marginBottom: 10, alignItems: 'center' }}>
            <CalendarClock size={15} style={{ margin: 0 }} />
            <div style={{ flex: 1, minWidth: 0 }}>
              <strong>Missed while Steadesk was closed or busy</strong>
              <p className="truncate">{task.title}</p>
            </div>
            <button type="button" className="btn btn-quiet btn-sm" onClick={() => saved.skip(task)}>
              Dismiss
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!!blocked}
              onClick={() => saved.run(task)}
            >
              Run now
            </button>
          </div>
        ))}
      {working && !workingHere && live && (
        <div
          className={`notice${needsYou(live) ? ' notice-signal' : ''}`}
          role="status"
          style={{ marginBottom: 10, alignItems: 'center' }}
        >
          <span className={`lamp lamp-${needsYou(live) ? 'waiting' : 'working'}`} aria-hidden />
          <span className="truncate" style={{ flex: 1 }}>
            {needsYou(live) ? 'Needs your approval: ' : 'Working on: '}
            {live.query}
          </span>
          {live.sessionId && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => openChat(live.sessionId!)}
            >
              Show
            </button>
          )}
        </div>
      )}
    </>
  )

  return (
    <ThemeProvider>
      <div className={`window${sidebarOpen ? '' : ' sidebar-closed'}`}>
        <Sidebar
          view={page}
          sessions={session.sessions}
          activeId={view.sessionId}
          running={working && live ? { sessionId: live.sessionId, waiting: needsYou(live) } : null}
          search={search}
          onSearch={setSearch}
          searchRef={searchBox}
          onNewTask={newTask}
          onPage={setPage}
          onSettings={() => setSettingsOpen(true)}
          onCollapse={() => showSidebar(false)}
          onOpen={openChat}
          onRename={(id, name) => void session.rename(id, name)}
          onDelete={setDeleting}
        />

        <main className="main">
          <header className={`titlebar drag${page === 'chat' && !empty ? ' titlebar-ruled' : ''}`}>
            {!sidebarOpen && (
              <button
                type="button"
                className="icon-btn"
                onClick={() => showSidebar(true)}
                title={`Show sidebar (${shortcut('mod+b')})`}
                aria-label="Show sidebar"
              >
                <PanelLeft size={16} />
              </button>
            )}
            <span className="titlebar-title truncate">
              {page === 'chat' && !empty ? title : ''}
            </span>
            {!IS_MAC && <WindowControls />}
          </header>

          {page === 'connectors' ? (
            <ConnectorsPage />
          ) : page === 'activity' ? (
            <ActivityPage onOpenChat={openChat} />
          ) : page === 'saved' ? (
            <SavedTasksPage
              tasks={saved.tasks}
              blocked={blocked}
              onRun={saved.run}
              onSave={saved.save}
              onRemove={saved.remove}
            />
          ) : empty ? (
            <Home guide={guide} onPick={noModels || guide ? undefined : useDraft}>
              {notices}
              {composerCard}
            </Home>
          ) : (
            <>
              {view.loading ? (
                <div className="feed-wrap" aria-busy />
              ) : (
                <Feed
                  key={view.id}
                  turns={view.turns}
                  live={current}
                  sessionId={view.sessionId}
                  onRespond={session.respondApproval}
                  onOpenReplay={(turn, step) => setReplay({ turn, step })}
                  onRetry={useDraft}
                  onSaveTask={setSavingTask}
                />
              )}
              <div className="dock">
                <div className="column">
                  {notices}
                  {workingHere && (
                    <LiveView
                      onReplay={
                        current?.steps.length
                          ? () =>
                              setReplay({ turn: turns.length - 1, step: current.steps.length - 1 })
                          : undefined
                      }
                    />
                  )}
                  {composerCard}
                </div>
              </div>
            </>
          )}

          {problem && (
            <div className="toast" role="alert">
              {problem}
              <button
                type="button"
                className="icon-btn"
                aria-label="Dismiss"
                onClick={() => setProblem(null)}
              >
                <X size={14} />
              </button>
            </div>
          )}
        </main>
      </div>

      {replay && turns[replay.turn] && (
        <ReplayViewer
          steps={turns[replay.turn].steps}
          sessionId={view.sessionId}
          title={turns[replay.turn].query}
          initialIndex={replay.step}
          onClose={() => setReplay(null)}
        />
      )}
      {settingsOpen && (
        <SettingsDialog
          busy={working}
          notify={notify}
          onNotify={(on) => {
            localStorage.setItem(NOTIFY_KEY, String(on))
            setNotify(on)
          }}
          onKeysChanged={() => void loadModels()}
          onClose={() => setSettingsOpen(false)}
        />
      )}
      {savingTask !== null && (
        <SavedTaskEditor
          query={savingTask}
          onSave={(input) => saved.save(input)}
          onClose={() => setSavingTask(null)}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title="Delete this chat?"
          body={`“${deleting.title}” and its screenshots will be deleted. Files Steadesk changed stay as they are.`}
          action="Delete"
          onConfirm={() => {
            if (working && live?.sessionId === deleting.id) void session.stop()
            void session.removeSession(deleting.id)
          }}
          onClose={() => setDeleting(null)}
        />
      )}
    </ThemeProvider>
  )
}
