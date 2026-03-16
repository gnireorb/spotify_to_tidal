const COLORS = {
  MAX: 'bg-amber-500/20 text-amber-400 border-amber-500/30',
  HIGH: 'bg-cyan-500/20 text-cyan-400 border-cyan-500/30',
  STANDARD: 'bg-zinc-500/20 text-zinc-400 border-zinc-500/30',
}

export default function QualityBadge({ tier, count }) {
  if (!count) return null
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border ${COLORS[tier] || COLORS.STANDARD}`}>
      {tier} <span className="opacity-70">{count}</span>
    </span>
  )
}
