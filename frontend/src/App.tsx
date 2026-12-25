import { PositionsEditor } from '@/components/PositionsEditor'
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ConnectionIndicator } from '@/components/ConnectionIndicator'
import { CurveCategoryPane } from '@/components/CurveCategoryPane'
import { MeasurePane } from '@/components/MeasurePane'
import { NewSessionPane } from '@/components/NewSessionPane'
import { AutoRunBanner } from '@/components/AutoRunBanner'
import { MeasurementPage } from '@/components/MeasurementPage'
import { OperatorAlerts } from '@/components/OperatorAlerts'
import banner from '@/assets/banner.svg'
import { PicoConfigPane } from '@/components/PicoConfigPane'
import { RunDatePane } from '@/components/RunDatePane'
import { SessionPane } from '@/components/SessionPane'
import { SetupModeToggle } from '@/components/SetupModeToggle'
import { ResultsPage } from '@/components/ResultsPage'
import { ToolsPage, type Tool } from '@/components/ToolsPage'
import { VideoPanel } from '@/components/VideoPanel'
import { TopNav, type Page } from '@/components/TopNav'
import { Button } from '@/components/ui/button'
import { ThemeToggle } from '@/components/ThemeToggle'
import { UnitToggle } from '@/components/UnitToggle'
import { useConnectionStatus } from '@/hooks/useConnectionStatus'
import { useNavHistory } from '@/hooks/useNavHistory'
import { fetchCurves, fetchMeasurementKinds, fetchRuns, fetchSessions } from '@/lib/api'
import { useCaptureMode } from '@/lib/captureMode'
import { DEMO_CURVES, DEMO_RUNS, DEMO_SESSIONS } from '@/lib/demoFixtures'
import { AUTO_SESSION_KEY } from '@/lib/measurement'
import { localDay, NO_FILTERS } from '@/lib/results'
import type { RunSummary } from '@/lib/runs'
import type { SessionSummary } from '@/lib/sessions'
import { useSetupMode } from '@/lib/setupMode'
import { isLiveConnection, MEASUREMENT_KINDS, type CurveRecord } from '@/types'

/** A page of its own inside Results. */
type Detail =
  | { type: 'session'; id: string }
  | { type: 'day'; day: string }
  | { type: 'curves'; kind: string; day: string | null }

export default function App() {
  const { mode: captureMode, setMode: setCaptureMode } = useCaptureMode()
  const sandboxEnabled = captureMode === 'simulated'
  const [page, setPage] = useState<Page>('measure')
  const [detail, setDetail] = useState<Detail | null>(null)
  const [tool, setTool] = useState<Tool>('manual')
  // Kept here, so "Back to results" returns to the same filtered list.
  const [filters, setFilters] = useState(NO_FILTERS)
  const [openDays, setOpenDays] = useState<ReadonlySet<string>>(new Set())
  const listScroll = useRef(0)
  useNavHistory({ page, detail }, (nav) => {
    setPage(nav.page)
    // Closing a dialog also comes here. Keep the same object, so the view does
    // not scroll.
    setDetail((now) => (JSON.stringify(now) === JSON.stringify(nav.detail) ? now : nav.detail))
  })
  // A new screen starts at the top. The results list returns to its place.
  useLayoutEffect(() => {
    document.documentElement.scrollTop = page === 'results' && detail === null ? listScroll.current : 0
  }, [page, detail])
  function openDetail(next: Detail) {
    listScroll.current = document.documentElement.scrollTop
    setDetail(next)
  }
  const { mode: setupMode } = useSetupMode()
  const [showFullReminder, setShowFullReminder] = useState(false)
  // Fires only on the actual single -> full transition, not on mount (Full
  // is the default, and nagging every fresh load would make the reminder
  // background noise). Two panels reach ~34-44 V, well past what the Low
  // ADC range reads cleanly, so it's worth a nudge every time someone
  // flips into that setup, not just the first time ever.
  const prevSetupModeRef = useRef(setupMode)
  useEffect(() => {
    if (prevSetupModeRef.current === 'single' && setupMode === 'full') {
      setShowFullReminder(true)
    }
    prevSetupModeRef.current = setupMode
  }, [setupMode])
  // The link poll has nothing to do while fully offline - see
  // useConnectionStatus's docstring and ConnectionIndicator's one-shot
  // check, which takes over answering "is a link available" in that mode.
  const { status: connectionStatus, link: connectionLink } = useConnectionStatus(
    !sandboxEnabled,
  )
  // Seeded with the known vocabulary so manual measure has it before the
  // first fetch lands. GET /api/measurement-kinds and any kind already in
  // the library (an operator can save under a kind this list never
  // anticipated - see mpp_sdk/curves/record.py) fold in on top.
  const [seedKinds, setSeedKinds] = useState<string[]>([...MEASUREMENT_KINDS])
  // Holds only what was actually fetched from the server - demo mode never
  // writes into this, it's swapped out for the bundled fixtures below
  // instead. That keeps a stray real fetch response that lands late (a
  // toggle right after mount, say) from ever being able to clobber the
  // fixtures on screen.
  const [fetchedRecords, setFetchedRecords] = useState<CurveRecord[]>([])
  const [fetchedRuns, setFetchedRuns] = useState<RunSummary[]>([])
  const [fetchedSessions, setFetchedSessions] = useState<SessionSummary[]>([])
  const [reloadToken, setReloadToken] = useState(0)
  const records = sandboxEnabled ? DEMO_CURVES : fetchedRecords
  const runs = sandboxEnabled ? DEMO_RUNS : fetchedRuns
  // Sessions are never written in demo mode (see NewSessionPane/
  // SessionPane's sandbox gating) - Results shows only the one bundled
  // read-only fixture there, the same "swap the whole list" pattern as
  // records/runs above, not a filtered view of whatever a real backend
  // happens to have.
  const sessions = sandboxEnabled ? DEMO_SESSIONS : fetchedSessions

  // A failed initial load used to only reach the console - the operator
  // saw an empty list with no way to tell "nothing saved yet" from
  // "the request failed", and no way to retry short of reloading the page.
  const [curvesError, setCurvesError] = useState<string | null>(null)
  const [runsError, setRunsError] = useState<string | null>(null)
  const [sessionsError, setSessionsError] = useState<string | null>(null)

  useEffect(() => {
    // The demo fixtures' kinds ('baseline', 'dimmed') are already in the
    // seeded vocabulary - no server round trip needed, and none should
    // happen while showing someone the workbench with no backend at all.
    if (sandboxEnabled) return
    fetchMeasurementKinds()
      .then((fetched) => setSeedKinds((prev) => Array.from(new Set([...prev, ...fetched]))))
      .catch((e) => console.error('fetching measurement kinds failed', e))
  }, [sandboxEnabled])

  useEffect(() => {
    if (sandboxEnabled) return
    // A retry or reload can start while an older request is still out.
    // Only the newest one may set the list or the error, or a slow stale
    // answer would overwrite the current state.
    let current = true
    fetchCurves()
      .then((data) => {
        if (!current) return
        setFetchedRecords(data)
        setCurvesError(null)
      })
      .catch((e) => {
        console.error('fetching curves failed', e)
        if (current) setCurvesError(e instanceof Error ? e.message : String(e))
      })
    return () => {
      current = false
    }
  }, [reloadToken, sandboxEnabled])

  useEffect(() => {
    if (sandboxEnabled) return
    let current = true
    fetchRuns()
      .then((data) => {
        if (!current) return
        setFetchedRuns(data)
        setRunsError(null)
      })
      .catch((e) => {
        console.error('fetching runs failed', e)
        if (current) setRunsError(e instanceof Error ? e.message : String(e))
      })
    return () => {
      current = false
    }
  }, [reloadToken, sandboxEnabled])

  useEffect(() => {
    if (sandboxEnabled) return
    fetchSessions()
      .then((list) => {
        setFetchedSessions(list)
        setSessionsError(null)
      })
      .catch((e) => {
        console.error('fetching sessions failed', e)
        setSessionsError(e instanceof Error ? e.message : String(e))
      })
  }, [reloadToken, sandboxEnabled])

  // 'firmware-replay' ("Replay on the board") needs a real board on the
  // other end of a real link - ConnectionIndicator already refuses to let
  // someone select it without one, but the link can also drop out from
  // under an already-selected mode. This is the other half of that rule:
  // fall back the moment it's no longer true, rather than leaving the
  // indicator showing a mode that cannot work.
  useEffect(() => {
    if (captureMode === 'firmware-replay' && connectionStatus !== 'connected') {
      setCaptureMode('hardware')
    }
  }, [captureMode, connectionStatus, setCaptureMode])

  const byKind = useMemo(() => {
    const groups = new Map<string, CurveRecord[]>()
    for (const kind of seedKinds) groups.set(kind, [])
    for (const record of records) {
      if (!groups.has(record.measurement)) groups.set(record.measurement, [])
      groups.get(record.measurement)?.push(record)
    }
    // Newest first: GET /api/curves returns records in on-disk filename
    // order, oldest first. The workbench's saved-curves table assumes records[0] is newest.
    for (const bucket of groups.values()) {
      bucket.sort((a, b) => b.captured_at.localeCompare(a.captured_at))
    }
    return groups
  }, [seedKinds, records])

  const kinds = useMemo(() => Array.from(byKind.keys()), [byKind])

  const reload = () => setReloadToken((t) => t + 1)

  function goTo(next: Page) {
    listScroll.current = 0
    setPage(next)
    setDetail(null)
    // A campaign saves runs while the person is on Measure.
    if (next === 'results') reload()
  }

  // The Measurement page follows the session id in this key. It is the only
  // way in from outside: it takes no prop for it.
  function openInMeasure(id: string) {
    try {
      localStorage.setItem(AUTO_SESSION_KEY, id)
    } catch {
      // Private window: Measure still lists the unfinished sessions.
    }
    goTo('measure')
  }

  let content
  if (page === 'measure') {
    content = <MeasurementPage connected={isLiveConnection(connectionStatus)} />
  } else if (page === 'tools') {
    let pane
    if (tool === 'pico') {
      pane = <PicoConfigPane connected={isLiveConnection(connectionStatus)} />
    } else if (tool === 'positions') {
      pane = <PositionsEditor />
    } else if (tool === 'camera') {
      pane = <VideoPanel />
    } else if (tool === 'checklist' && !sandboxEnabled) {
      pane = (
        <NewSessionPane
          setupMode={setupMode}
          onCreated={(session) => {
            reload()
            setPage('results')
            setDetail({ type: 'session', id: session.id })
          }}
        />
      )
    } else {
      pane = (
        <MeasurePane
          kinds={kinds}
          byKind={byKind}
          curves={records}
          connected={isLiveConnection(connectionStatus)}
          connectionStatus={connectionStatus}
          onSaved={reload}
          onRunSaved={reload}
        />
      )
    }
    content = (
      <ToolsPage
        tool={tool === 'checklist' && sandboxEnabled ? 'manual' : tool}
        onSelect={setTool}
        canCreateChecklist={!sandboxEnabled}
      >
        {pane}
      </ToolsPage>
    )
  } else if (detail === null) {
    content = (
      <ResultsPage
        sessions={sessions}
        runs={runs}
        curves={records}
        filters={filters}
        onFilters={setFilters}
        onOpenSession={(id) => openDetail({ type: 'session', id })}
        onOpenDay={(day) => openDetail({ type: 'day', day })}
        onOpenKind={(kind, day) => openDetail({ type: 'curves', kind, day })}
        toggled={openDays}
        onToggled={setOpenDays}
        onRunsChanged={reload}
      />
    )
  } else {
    let pane
    if (detail.type === 'curves') {
      pane = (
        <CurveCategoryPane
          // A fresh pane per kind, so select mode never carries over.
          key={detail.kind}
          kind={detail.kind}
          records={(byKind.get(detail.kind) ?? []).filter(
            (r) => detail.day === null || localDay(r.captured_at) === detail.day,
          )}
          onDeleted={reload}
        />
      )
    } else if (detail.type === 'day') {
      pane = (
        <RunDatePane
          key={detail.day}
          date={detail.day}
          runs={runs
            .filter((r) => localDay(r.captured_at) === detail.day)
            .sort((a, b) => b.captured_at.localeCompare(a.captured_at))}
          curves={records}
          onRunsChanged={reload}
        />
      )
    } else {
      const summary = sessions.find((s) => s.id === detail.id)
      pane = (
        <>
          {summary?.auto && !sandboxEnabled && (
            <Button className="self-start" onClick={() => openInMeasure(detail.id)}>
              {summary.auto.complete ? 'Open the report in Measure' : 'Resume in Measure'}
            </Button>
          )}
          <SessionPane
            key={detail.id}
            id={detail.id}
            sandbox={sandboxEnabled}
            onChanged={reload}
            onDeleted={() => {
              reload()
              setDetail(null)
            }}
          />
        </>
      )
    }
    content = (
      <>
        <Button variant="outline" size="sm" className="self-start print:hidden" onClick={() => setDetail(null)}>
          Back to results
        </Button>
        {pane}
      </>
    )
  }

  return (
    <div className="flex min-h-svh flex-col">
      {/* Brand navy in both themes, because the logo is white. "dark" gives the
          controls in the header the colours that read on it. */}
      <header className="dark top-0 z-20 sm:sticky flex flex-wrap items-center justify-between gap-3 border-b bg-[#0C1640] px-4 py-3 text-foreground print:hidden">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <h1>
            <img src={banner} alt="mpp-sdk Workbench" className="h-9 w-auto" />
          </h1>
          <TopNav page={page} onSelect={goTo} />
        </div>
        {/* flex-wrap here and on the header itself: none of these three
            controls can shrink (buttonVariants is whitespace-nowrap), and
            the connection pill's label runs as long as "Replay on the
            board" - wrapping beats clipping the one control here that
            also doubles as the capture-mode trigger. */}
        <div className="flex flex-wrap items-center gap-2">
          {page !== 'measure' && (
            <>
              <SetupModeToggle />
              <UnitToggle />
            </>
          )}
          <ThemeToggle />
          {/* Connection health is a link problem, not a per-pane one - it
              stays visible on every page.
              Also the capture-mode menu - see lib/captureMode.ts. */}
          <ConnectionIndicator status={connectionStatus} link={connectionLink} />
        </div>
      </header>

      <OperatorAlerts />
      {page !== 'measure' && <AutoRunBanner onOpen={() => goTo('measure')} />}

      {sandboxEnabled && (
        <div className="border-b border-violet-500/30 bg-violet-500/10 px-4 py-1.5 text-center text-xs font-medium text-violet-700 dark:text-violet-300">
          Demo: showing bundled sample data, not your library. No live board, no writes.
        </div>
      )}

      {/* Outside demo mode only - sandbox mode never fetches, so any
          error here is left over from before it was entered and would be
          stale (see the fetch effects above, which skip the request but
          not the previous error state). A failed load must not read as
          "nothing saved yet" - that empty state means something different
          to an operator deciding whether to trust the library. */}
      {!sandboxEnabled && (curvesError || runsError || sessionsError) && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-destructive/40 bg-destructive/10 px-4 py-1.5 text-xs font-medium text-destructive">
          <span>
            {curvesError && `Couldn't load your saved curves: ${curvesError}. `}
            {runsError && `Couldn't load your saved runs: ${runsError}. `}
            {sessionsError && `Couldn't load your saved sessions: ${sessionsError}. `}
            Check the connection to the Pi and try again.
          </span>
          <button
            type="button"
            onClick={() => setReloadToken((t) => t + 1)}
            className="shrink-0 rounded-md border border-destructive/40 px-2 py-0.5 hover:bg-destructive/20"
          >
            Retry
          </button>
        </div>
      )}

      {showFullReminder && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-500/30 bg-amber-500/10 px-4 py-1.5 text-xs font-medium text-amber-800 dark:text-amber-300">
          <span>
            Full setup: two panels reach ~34-44 V. Move the ADC jumpers to Mid and set the ranges in the Pico
            Config page (no reflash), then check it against a meter (docs/hardware_v1/calibration.md).
          </span>
          <button
            type="button"
            onClick={() => setShowFullReminder(false)}
            className="shrink-0 rounded-md border border-amber-500/40 px-2 py-0.5 hover:bg-amber-500/20"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="flex flex-1">
        <main className="min-w-0 flex-1 overflow-y-auto p-4 md:p-6">
          <div className="mx-auto flex max-w-4xl flex-col gap-4">{content}</div>
        </main>
      </div>
    </div>
  )
}
