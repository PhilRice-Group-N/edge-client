import { ERROR_TEXT } from '@/lib'
import { ServiceError, type ServiceErrorCode } from '../types'

const isCode = (c: unknown): c is ServiceErrorCode => typeof c === 'string' && Object.hasOwn(ERROR_TEXT, c)

/** One same-origin JSON call. Every failure becomes a ServiceError; anything unrecognised is `unreachable`. */
export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, body === undefined ? { method } : { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  } catch {
    throw new ServiceError('unreachable')
  }
  if (res.status === 204) return undefined as T
  const data = (await res.json().catch(() => undefined)) as { error?: { code?: unknown; message?: string } } | undefined
  if (res.ok && data !== undefined) return data as T
  const error = data?.error
  throw isCode(error?.code) ? new ServiceError(error.code, error.message) : new ServiceError('unreachable')
}

/** A path segment from an ID the server issued. */
export const seg = encodeURIComponent
