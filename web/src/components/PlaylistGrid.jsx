import { useState } from 'react'
import { Music, Send, Search, CheckCircle2, Heart, Lock } from 'lucide-react'

export default function PlaylistGrid({ playlists, onTransfer, onBatchTransfer, history }) {
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState(new Set())

  const transferred = new Set(history.filter(h => h.status === 'done').map(h => h.playlist_name))

  const filtered = playlists.filter(p =>
    p.name.toLowerCase().includes(search.toLowerCase())
  )

  const isReadable = (pl) => pl.readable !== false
  const selectable = filtered.filter(isReadable)
  const lockedCount = filtered.length - selectable.length

  const toggle = (id) => {
    setSelected(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }

  const selectAll = () => {
    if (selected.size === selectable.length) {
      setSelected(new Set())
    } else {
      setSelected(new Set(selectable.map(p => p.id)))
    }
  }

  const transferSelected = () => {
    const items = selectable
      .filter(pl => selected.has(pl.id))
      .map(pl => ({ id: pl.id, name: pl.name }))
    if (items.length > 0) {
      onBatchTransfer(items)
      setSelected(new Set())
    }
  }

  return (
    <div className="mt-8">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-semibold text-zinc-200">
          Your Playlists
          <span className="text-zinc-500 text-sm font-normal ml-2">({playlists.length})</span>
        </h2>
      </div>

      {/* Search + bulk actions */}
      <div className="flex flex-col sm:flex-row gap-3 mb-6">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-zinc-500" />
          <input
            type="text"
            placeholder="Search playlists..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-10 pr-4 py-2.5 bg-zinc-900 border border-zinc-800 rounded-lg text-sm text-zinc-200 placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-tidal/50 focus:border-tidal/50"
          />
        </div>
        <div className="flex gap-2">
          <button
            onClick={selectAll}
            className="px-4 py-2.5 bg-zinc-900 border border-zinc-800 rounded-lg text-sm text-zinc-400 hover:text-zinc-200 hover:border-zinc-700 transition-colors"
          >
            {selected.size === selectable.length ? 'Deselect all' : 'Select all'}
          </button>
          {selected.size > 0 && (
            <button
              onClick={transferSelected}
              className="px-4 py-2.5 bg-tidal/20 border border-tidal/30 rounded-lg text-sm text-tidal font-medium hover:bg-tidal/30 transition-colors flex items-center gap-2"
            >
              <Send className="w-4 h-4" />
              Sync {selected.size} playlist{selected.size > 1 ? 's' : ''}
            </button>
          )}
        </div>
      </div>

      {/* Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
        {filtered.map((pl) => {
          const isTransferred = transferred.has(pl.name)
          const isSelected = selected.has(pl.id)
          const locked = !isReadable(pl)

          return (
            <div
              key={pl.id}
              onClick={() => !locked && toggle(pl.id)}
              title={locked
                ? "Spotify no longer exposes the tracks of playlists you don't own. Duplicate it into your library on Spotify, then sync the copy."
                : undefined}
              className={`group relative flex items-center gap-3 p-3 rounded-xl border transition-all ${
                locked
                  ? 'bg-zinc-900/30 border-zinc-800/60 opacity-50 cursor-not-allowed'
                  : isSelected
                    ? 'bg-tidal/5 border-tidal/30 ring-1 ring-tidal/20 cursor-pointer'
                    : 'bg-zinc-900/50 border-zinc-800 hover:border-zinc-700 hover:bg-zinc-900 cursor-pointer'
              }`}
            >
              {/* Image or icon */}
              <div className={`w-12 h-12 rounded-lg overflow-hidden flex-shrink-0 flex items-center justify-center ${
                pl.is_liked ? 'bg-gradient-to-br from-indigo-600 to-purple-500' : 'bg-zinc-800'
              }`}>
                {pl.is_liked ? (
                  <Heart className="w-5 h-5 text-white fill-white" />
                ) : pl.image ? (
                  <img src={pl.image} alt="" className="w-full h-full object-cover" />
                ) : (
                  <Music className="w-5 h-5 text-zinc-600" />
                )}
              </div>

              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-zinc-200 truncate">{pl.name}</p>
                <p className="text-xs text-zinc-500">
                  {locked ? 'Not available' : `${pl.tracks} track${pl.tracks !== 1 ? 's' : ''}`}
                  {pl.owner && <span> · {pl.owner}</span>}
                </p>
              </div>

              {/* Status indicators */}
              <div className="flex items-center gap-2">
                {locked && (
                  <Lock className="w-4 h-4 text-zinc-600 flex-shrink-0" />
                )}
                {!locked && isTransferred && (
                  <CheckCircle2 className="w-4 h-4 text-tidal flex-shrink-0" />
                )}
                {!locked && !isTransferred && (
                  <button
                    onClick={(e) => {
                      e.stopPropagation()
                      onTransfer(pl.id, pl.name)
                    }}
                    className="opacity-0 group-hover:opacity-100 p-1.5 rounded-lg bg-tidal/20 text-tidal hover:bg-tidal/30 transition-all"
                    title="Sync to Tidal"
                  >
                    <Send className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              {/* Selection checkbox */}
              <div className={`w-5 h-5 rounded-md border flex-shrink-0 flex items-center justify-center transition-colors ${
                locked
                  ? 'border-zinc-800'
                  : isSelected
                    ? 'bg-tidal border-tidal'
                    : 'border-zinc-700 group-hover:border-zinc-500'
              }`}>
                {isSelected && (
                  <svg className="w-3 h-3 text-black" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                  </svg>
                )}
              </div>
            </div>
          )
        })}
      </div>

      {lockedCount > 0 && (
        <p className="mt-4 text-xs text-zinc-600 flex items-center gap-1.5">
          <Lock className="w-3 h-3 flex-shrink-0" />
          {lockedCount} playlist{lockedCount > 1 ? 's' : ''} can't be synced — since
          February 2026 Spotify only exposes the tracks of playlists you own or
          collaborate on. Duplicate them into your library on Spotify to sync them.
        </p>
      )}

      {filtered.length === 0 && (
        <p className="text-center text-zinc-600 py-12">
          {search ? 'No playlists match your search' : 'No playlists found'}
        </p>
      )}
    </div>
  )
}
