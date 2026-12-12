import type { EdgeServices } from './types'
import { createHttpServices } from './http'
import { createMockServices } from './mock'
import { readScenario } from './mock/scenario'

// The condition is a build-time constant, so a production build drops the mocks.
export const services: EdgeServices = import.meta.env.VITE_EDGE_SERVICES === 'mock' ? createMockServices(readScenario()) : createHttpServices()
