import { makeConfig } from './playwright.config'

// Test workers inherit this, so e2e/helpers.ts sees HTTP mode too.
process.env.E2E_MODE = 'http'

export default makeConfig(true)
