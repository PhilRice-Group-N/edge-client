import type { EdgeServices } from './types'
import { createMockServices } from './mock'
import { readScenario } from './mock/scenario'

export const services: EdgeServices = createMockServices(readScenario())
export { pressButton } from './mock/capture'
