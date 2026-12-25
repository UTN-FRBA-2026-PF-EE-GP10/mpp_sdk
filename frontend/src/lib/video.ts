// Client side of /api/video (scripts/curve_tracer/routes_video.py).

import { parseJsonOrThrow } from '@/lib/api'

export interface VideoStatus {
  available: boolean
  device: string | null
  streaming: boolean
  clients: number
  error: string | null
}

export async function fetchVideoStatus(): Promise<VideoStatus> {
  const r = await fetch('/api/video/status', { cache: 'no-store' })
  return (await parseJsonOrThrow(r, 'GET /api/video/status')) as VideoStatus
}

export async function fetchSnapshot(): Promise<Blob> {
  const r = await fetch('/api/video/snapshot', { cache: 'no-store' })
  if (!r.ok) await parseJsonOrThrow(r, 'GET /api/video/snapshot')
  return await r.blob()
}

/** The part of the Network Information API used here. Safari and Firefox do not have it. */
export interface ConnectionInfo extends Partial<EventTarget> {
  type?: string
  effectiveType?: string
  saveData?: boolean
}

export function browserConnection(): ConnectionInfo | undefined {
  return (navigator as { connection?: ConnectionInfo }).connection
}

export function isMetered(c: ConnectionInfo | undefined): boolean {
  if (!c) return false
  return (
    c.type === 'cellular' ||
    c.saveData === true ||
    ['slow-2g', '2g', '3g'].includes(c.effectiveType ?? '')
  )
}

export type VideoChoice = 'play' | 'pause'
const CHOICE_KEY = 'mpp-video-choice'

export function readChoice(): VideoChoice | null {
  try {
    const v = localStorage.getItem(CHOICE_KEY)
    return v === 'play' || v === 'pause' ? v : null
  } catch {
    return null
  }
}

export function writeChoice(choice: VideoChoice): void {
  try {
    localStorage.setItem(CHOICE_KEY, choice)
  } catch {
    // Private mode: the choice lasts for this view only.
  }
}

/** A metered link wins over the stored choice. A browser that does not tell the
 * link type can be on a phone, so it plays only after the user chose to play. */
export function startsPaused(c: ConnectionInfo | undefined, choice: VideoChoice | null): boolean {
  if (isMetered(c)) return true
  return c ? choice === 'pause' : choice !== 'play'
}

export function formatBytes(bytes: number): string {
  return bytes < 1e6 ? `${Math.round(bytes / 1e3)} kB` : `${(bytes / 1e6).toFixed(1)} MB`
}

/** Splits a multipart MJPEG stream into pictures. */
export class MultipartParser {
  private buf: Uint8Array<ArrayBuffer> = new Uint8Array(0)

  feed(chunk: Uint8Array): Uint8Array<ArrayBuffer>[] {
    const joined = new Uint8Array(this.buf.length + chunk.length)
    joined.set(this.buf)
    joined.set(chunk, this.buf.length)
    this.buf = joined
    const frames: Uint8Array<ArrayBuffer>[] = []
    for (;;) {
      const end = this.headEnd()
      if (end < 0) return frames
      const head = new TextDecoder().decode(this.buf.subarray(0, end))
      const start = end + 4
      const stop = start + Number(/content-length:\s*(\d+)/i.exec(head)?.[1] ?? 0)
      if (this.buf.length < stop) return frames
      if (stop > start) frames.push(this.buf.slice(start, stop))
      this.buf = this.buf.slice(stop)
    }
  }

  private headEnd(): number {
    const b = this.buf
    for (let i = 0; i + 3 < b.length; i++) {
      if (b[i] === 13 && b[i + 1] === 10 && b[i + 2] === 13 && b[i + 3] === 10) return i
    }
    return -1
  }
}

/** Reads the stream until it ends or `signal` aborts. An <img> cannot count bytes,
 * and some browsers keep its connection open after it is removed. */
export async function readStream(
  signal: AbortSignal,
  onFrame: (jpeg: Blob) => void,
  onBytes: (n: number) => void,
): Promise<void> {
  // plain=1: Safari gives no data for the multipart content type.
  const r = await fetch('/api/video/stream?plain=1', { signal, cache: 'no-store' })
  if (!r.ok || !r.body) throw new Error(`GET /api/video/stream -> ${r.status}`)
  const reader = r.body.getReader()
  const parser = new MultipartParser()
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    onBytes(value.length)
    const frame = parser.feed(value).at(-1)
    if (frame) onFrame(new Blob([frame], { type: 'image/jpeg' }))
  }
}
