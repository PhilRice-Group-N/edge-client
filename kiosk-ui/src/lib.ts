import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'
import { ServiceError, type ServiceErrorCode, type SyncStatus } from '@/services/types'

export const cn = (...v: ClassValue[]) => twMerge(clsx(v))

export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
export const isUuid = (s: string) => UUID_RE.test(s.trim())

export const formatTime = (iso: string | null) => (iso ? new Date(iso).toLocaleTimeString('en-GB') : '—')

/** The folder-safe start of a storage label: the same rule as `create_session` in edge/api/local/routes.py. */
export const storageLabelBase = (variety: string | null) => (variety?.trim() || 'Session').replace(/\s+/g, '-').replace(/[^A-Za-z0-9._-]/g, '-')

export const toCode = (e: unknown): ServiceErrorCode => (e instanceof ServiceError ? e.code : 'unreachable')

/** Screens never build error text themselves; they map ServiceError codes here. */
export const ERROR_TEXT: Record<ServiceErrorCode, string> = {
  unreachable: 'Could not reach the edge service.',
  not_found: 'Device not found',
  capture_timeout: 'Capture timed out. The camera may be stuck: restart the device.',
  capture_qc_failed: 'Capture QC failed (blur or saturation). Recapture this sample.',
  submit_failed: 'Could not queue the session.',
  save_failed: 'Save failed: check app permissions',
  invalid: 'Invalid input',
}

/** The real outbox queue (GET /local/sync/status): what is waiting, what the server has acknowledged. */
export const queueText = (q: SyncStatus | null) => {
  if (!q) return '—'
  const { held, queued, acknowledged, quarantinedConflict, failed } = q.counts
  const review = quarantinedConflict + failed
  const parts = [`${queued} queued`, `${acknowledged} sent`, held ? `${held} in open sessions` : '', review ? `${review} need review` : '']
  const counts = parts.filter(Boolean).join(' · ')
  // The server refused the credential: sync is paused with every entry kept, so the counts still matter.
  if (q.device === 'unauthorized') return `Paused: enroll the device again · ${counts}`
  if (q.sync === 'disabled') return `${counts} (sync off)`
  return q.connection === 'offline' ? `${counts} (offline)` : counts
}
