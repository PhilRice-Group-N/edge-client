import { describe, expect, it } from 'vitest'
import { queueText } from './lib'
import type { SyncStatus } from './services/types'

const status = (over: Partial<SyncStatus> = {}, counts: Partial<SyncStatus['counts']> = {}): SyncStatus => ({
  device: 'registered',
  sync: 'enabled',
  connection: 'online',
  counts: { held: 0, queued: 0, acknowledged: 0, quarantinedConflict: 0, failed: 0, ...counts },
  lastAcknowledgedAt: null,
  lastError: null,
  ...over,
})

describe('queueText', () => {
  it('shows a dash until the status loads', () => expect(queueText(null)).toBe('—'))
  it('always shows queued and sent', () => expect(queueText(status({}, { queued: 2, acknowledged: 5 }))).toBe('2 queued · 5 sent'))
  it('adds held pairs and entries that need review', () =>
    expect(queueText(status({}, { held: 3, quarantinedConflict: 1, failed: 1 }))).toBe('0 queued · 0 sent · 3 in open sessions · 2 need review'))
  it('says when sync is off', () => expect(queueText(status({ sync: 'disabled' }, { queued: 1 }))).toBe('1 queued · 0 sent (sync off)'))
  it('says when sync is on but the server cannot be reached', () => expect(queueText(status({ connection: 'offline' }, { queued: 3 }))).toBe('3 queued · 0 sent (offline)'))
  it('keeps the counts visible when the server refused the credential', () =>
    expect(queueText(status({ device: 'unauthorized' }, { queued: 4, failed: 1 }))).toBe('Paused: enroll the device again · 4 queued · 0 sent · 1 need review'))
})
