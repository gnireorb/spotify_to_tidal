import { ArrowRightLeft } from 'lucide-react'

export default function Header() {
  return (
    <header className="border-b border-zinc-800 bg-zinc-950/80 backdrop-blur-sm sticky top-0 z-50">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4 flex items-center gap-3">
        <ArrowRightLeft className="w-6 h-6 text-tidal" />
        <h1 className="text-xl font-bold tracking-tight">
          <span className="text-spotify">Spotify</span>
          <span className="text-zinc-500 mx-2">→</span>
          <span className="text-tidal">Tidal</span>
          <span className="text-zinc-400 ml-2 font-medium">Sync</span>
        </h1>
      </div>
    </header>
  )
}
