import type { EdgeServices } from '../types'
import { createCapture } from './capture'
import { createDevice } from './device'
import { createSessions } from './sessions'
import { createSettings } from './settings'
import { createSubmission } from './submission'
import { createSync } from './sync'
import { createTraining } from './training'
import type { Scenario } from './scenario'

export function createMockServices(sc: Scenario): EdgeServices {
  return {
    health: { dataSource: async () => 'fixture' },
    device: createDevice(sc),
    capture: createCapture(sc),
    sessions: createSessions(sc),
    submission: createSubmission(sc),
    training: createTraining(sc),
    settings: createSettings(sc),
    sync: createSync(),
  }
}
