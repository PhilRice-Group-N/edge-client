import { useEffect, useState } from 'react'
import { services } from '@/services'
import type { DataSource } from '@/services/types'

type Source = DataSource | 'synthetic'

/** Provenance strip: synthetic/fixture stays labelled synthetic; genuine says so. Unknown → synthetic. */
export function DemoBadge({ source }: { source?: Source }) {
  const genuine = source === 'genuine'
  return genuine ? (
    <span className="rounded-full border border-border px-3 text-xs font-medium text-muted-foreground">Genuine capture · results experimental</span>
  ) : (
    <span className="rounded-full border border-warning bg-warning-subtle px-3 text-xs font-medium text-warning">Demo · synthetic data</span>
  )
}

let cached: Promise<DataSource> | null = null

/** Reads the edge's capture provenance once; stays 'fixture' until known or on error. */
export function useDataSource(): DataSource {
  const [ds, setDs] = useState<DataSource>('fixture')
  useEffect(() => {
    let live = true
    cached ??= services.health.dataSource().catch(() => 'fixture' as const)
    void cached.then((v) => live && setDs(v))
    return () => {
      live = false
    }
  }, [])
  return ds
}
