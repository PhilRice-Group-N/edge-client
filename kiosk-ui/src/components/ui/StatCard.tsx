import { Card } from './Card'

export function StatCard({ label, value }: { label: string; value: string | number }) {
  return (
    <Card className="flex-1 text-center">
      <p className="text-3xl font-bold tabular-nums">{value}</p>
      <p className="text-sm text-fg-muted">{label}</p>
    </Card>
  )
}
