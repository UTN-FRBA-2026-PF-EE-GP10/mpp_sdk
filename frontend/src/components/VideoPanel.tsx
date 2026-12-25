import { Camera, Pause, Play } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { usePolling } from '@/hooks/usePolling'
import { useCaptureMode } from '@/lib/captureMode'
import {
  browserConnection,
  fetchSnapshot,
  fetchVideoStatus,
  formatBytes,
  isMetered,
  readChoice,
  readStream,
  startsPaused,
  writeChoice,
} from '@/lib/video'

const STATUS_POLL_MS = 30_000
const RETRY_MS = 3000
const MAX_RETRIES = 3
export const IDLE_LIMIT_MS = 10 * 60_000

type PauseReason = 'user' | 'metered' | 'idle' | 'failed'

const PAUSE_NOTE: Record<PauseReason, string | null> = {
  user: null,
  metered: 'This connection can cost money, so the video does not start by itself.',
  idle: 'Still watching? The video stopped to save data.',
  failed: 'The camera stream stopped.',
}

/** The bench camera, with a line that says why when there is no picture to offer. */
export function VideoPanel({ idleLimitMs = IDLE_LIMIT_MS }: { idleLimitMs?: number }) {
  const { mode } = useCaptureMode()
  const [hidden, setHidden] = useState(document.visibilityState === 'hidden')
  const [available, setAvailable] = useState<boolean | null>(null)

  useEffect(() => {
    const onChange = () => setHidden(document.visibilityState === 'hidden')
    document.addEventListener('visibilitychange', onChange)
    return () => document.removeEventListener('visibilitychange', onChange)
  }, [])

  usePolling(
    fetchVideoStatus,
    (s) => setAvailable(s.available),
    // A lost poll does not mean that the camera is gone.
    () => {},
    STATUS_POLL_MS,
    mode !== 'simulated' && !hidden,
  )

  if (available && mode !== 'simulated') {
    return <Video hidden={hidden} idleLimitMs={idleLimitMs} />
  }
  return (
    <p className="text-sm text-muted-foreground">
      {mode === 'simulated'
        ? 'Demo mode has no camera.'
        : available === null
          ? 'Looking for the camera...'
          : 'The workbench has no camera.'}
    </p>
  )
}

function Video({ hidden, idleLimitMs }: { hidden: boolean; idleLimitMs: number }) {
  const [paused, setPaused] = useState<PauseReason | null>(() => {
    const link = browserConnection()
    if (!startsPaused(link, readChoice())) return null
    return isMetered(link) ? 'metered' : 'user'
  })
  const [bytes, setBytes] = useState(0)
  const [picture, setPicture] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const url = useRef<string | null>(null)
  const streaming = paused === null && !hidden

  const show = useCallback((jpeg: Blob) => {
    if (url.current) URL.revokeObjectURL(url.current)
    url.current = URL.createObjectURL(jpeg)
    setPicture(url.current)
  }, [])
  useEffect(
    () => () => {
      if (url.current) URL.revokeObjectURL(url.current)
      url.current = null
    },
    [],
  )

  useEffect(() => {
    if (!streaming) return
    const abort = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let failures = 0

    async function connect() {
      try {
        await readStream(
          abort.signal,
          (jpeg) => {
            if (abort.signal.aborted) return
            failures = 0
            show(jpeg)
          },
          (n) => setBytes((b) => b + n),
        )
      } catch {
        // A refused or broken stream gets the same retry as one that ends.
      }
      if (abort.signal.aborted) return
      failures += 1
      if (failures > MAX_RETRIES) setPaused('failed')
      else timer = setTimeout(() => void connect(), RETRY_MS)
    }
    void connect()
    return () => {
      abort.abort()
      clearTimeout(timer)
    }
  }, [streaming, show])

  useEffect(() => {
    if (!streaming) return
    const timer = setTimeout(() => setPaused('idle'), idleLimitMs)
    return () => clearTimeout(timer)
  }, [streaming, idleLimitMs])

  useEffect(() => {
    const link = browserConnection()
    if (!link?.addEventListener) return
    let was = isMetered(link)
    // Only the change to a metered link pauses: the user may have pressed Play on one.
    const onChange = () => {
      const now = isMetered(link)
      if (now && !was) setPaused((p) => p ?? 'metered')
      was = now
    }
    link.addEventListener('change', onChange)
    return () => link.removeEventListener?.('change', onChange)
  }, [])

  function choose(play: boolean) {
    writeChoice(play ? 'play' : 'pause')
    setNote(null)
    setPaused(play ? null : 'user')
  }

  async function snapshot() {
    setBusy(true)
    setNote(null)
    try {
      const jpeg = await fetchSnapshot()
      setBytes((b) => b + jpeg.size)
      show(jpeg)
    } catch {
      setNote('The camera gave no picture.')
    } finally {
      setBusy(false)
    }
  }

  const message = note ?? (paused && PAUSE_NOTE[paused])
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Bench camera
          <span className="text-sm font-normal text-muted-foreground tabular-nums">
            {formatBytes(bytes)} received
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {picture && (
          <img
            src={picture}
            alt="Bench camera"
            className={'w-full max-w-lg rounded-md ' + (paused ? 'opacity-60' : '')}
          />
        )}
        {paused ? (
          <p className="text-sm font-medium">Paused - no video data used</p>
        ) : (
          !picture && <p className="text-sm text-muted-foreground">The camera starts...</p>
        )}
        {message && <p className="text-sm text-muted-foreground">{message}</p>}
        <div className="flex flex-wrap gap-2">
          {paused ? (
            <>
              <Button size="sm" onClick={() => choose(true)}>
                <Play /> {paused === 'idle' ? 'Resume video' : 'Play video'}
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => void snapshot()}>
                <Camera /> {busy ? 'Taking a picture...' : 'Take one picture'}
              </Button>
            </>
          ) : (
            <Button size="sm" variant="outline" onClick={() => choose(false)}>
              <Pause /> Pause video
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  )
}
