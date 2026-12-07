import { Wheat } from 'lucide-react'

export function Logo({ size = 40, onGradient }: { size?: number; onGradient?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex items-center justify-center rounded-md bg-primary text-primary-fg" style={{ width: size, height: size }}>
        <Wheat size={size * 0.6} />
      </span>
      <span className={onGradient ? 'text-xl font-semibold text-on-gradient' : 'text-xl font-semibold'}>GrainVision</span>
    </div>
  )
}
