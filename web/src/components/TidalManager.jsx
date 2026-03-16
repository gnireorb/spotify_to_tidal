import { useState, useEffect, useRef } from 'react'
import { Trash2, AlertTriangle, Loader2, Music, RefreshCw, Link2, ExternalLink, ChevronDown, ChevronRight } from 'lucide-react'

const QUALITY_COLORS = {
  MAX: 'bg-amber-500/20 text-amber-400 border-amber-500/30',
  LOSSLESS: 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30',
  HIGH: 'bg-cyan-500/20 text-cyan-400 border-cyan-500/30',
  STANDARD: 'bg-zinc-500/20 text-zinc-400 border-zinc-500/30',
}

function QBadge({ tier, count }) {
  if (!count) return null
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[10px] font-medium border ${QUALITY_COLORS[tier] || QUALITY_COLORS.STANDARD}`}>
      {tier} <span className="opacity-70">{count}</span>
    </span>
  )
}

function QDot({ tier }) {
  const colors = { MAX: 'bg-amber-400', LOSSLESS: 'bg-emerald-400', HIGH: 'bg-cyan-400', STANDARD: 'bg-zinc-500' }
  return <span className={`inline-block w-1.5 h-1.5 rounded-full ${colors[tier] || colors.STANDARD}`} title={tier} />
}

export default function TidalManager({ fullAccess }) {
  const [playlists, setPlaylists] = useState([])
  const [loading, setLoading] = useState(false)
  const [showConfirm, setShowConfirm] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [result, setResult] = useState(null)
  const [confirmText, setConfirmText] = useState('')
  // Device code auth state
  const [linkAuth, setLinkAuth] = useState(null) // { verification_uri, user_code }
  const [linkPolling, setLinkPolling] = useState(false)
  const pollRef = useRef(null)
  // Expanded playlist tracks
  const [expanded, setExpanded] = useState(null) // playlist id
  const [trackData, setTrackData] = useState({}) // { [playlistId]: { tracks, summary } }
  const [trackLoading, setTrackLoading] = useState(null) // playlist id

  const fetchPlaylists = async () => {
    setLoading(true)
    try {
      const res = await fetch('/api/tidal/playlists')
      const data = await res.json()
      if (Array.isArray(data)) setPlaylists(data)
    } catch (e) { console.error(e) }
    setLoading(false)
  }

  useEffect(() => { fetchPlaylists() }, [fullAccess])

  // Start device code auth
  const startLinkAuth = async () => {
    try {
      const res = await fetch('/api/auth/tidal-full', { method: 'POST' })
      const data = await res.json()
      setLinkAuth(data)
      setLinkPolling(true)
    } catch (e) { console.error(e) }
  }

  // Poll for auth completion
  useEffect(() => {
    if (!linkPolling) return
    pollRef.current = setInterval(async () => {
      try {
        const res = await fetch('/api/auth/tidal-full/poll', { method: 'POST' })
        if (res.status === 400) {
          // No pending auth (e.g. backend restarted) — reset
          clearInterval(pollRef.current)
          setLinkPolling(false)
          setLinkAuth(null)
          return
        }
        const data = await res.json()
        if (data.status === 'authenticated') {
          clearInterval(pollRef.current)
          setLinkPolling(false)
          setLinkAuth(null)
          fetchPlaylists()
          window.dispatchEvent(new Event('tidal-full-connected'))
        }
      } catch (e) { console.error(e) }
    }, 3000)
    return () => clearInterval(pollRef.current)
  }, [linkPolling])

  const deleteAll = async () => {
    setDeleting(true)
    setResult(null)
    try {
      const res = await fetch('/api/tidal/playlists', { method: 'DELETE' })
      const data = await res.json()
      setResult(data)
      setShowConfirm(false)
      setConfirmText('')
      fetchPlaylists()
    } catch (e) {
      setResult({ error: e.message })
    }
    setDeleting(false)
  }

  const togglePlaylist = async (id) => {
    if (expanded === id) { setExpanded(null); return }
    setExpanded(id)
    if (trackData[id]) return // already cached
    setTrackLoading(id)
    try {
      const res = await fetch(`/api/tidal/playlists/${id}/tracks`)
      const data = await res.json()
      setTrackData(prev => ({ ...prev, [id]: data }))
    } catch (e) { console.error(e) }
    setTrackLoading(null)
  }

  const formatDuration = (sec) => {
    const m = Math.floor(sec / 60)
    const s = sec % 60
    return `${m}:${s.toString().padStart(2, '0')}`
  }

  const deleteSingle = async (id, name) => {
    try {
      await fetch(`/api/tidal/playlists/${id}`, { method: 'DELETE' })
      setPlaylists(prev => prev.filter(p => p.id !== id))
    } catch (e) { console.error(e) }
  }

  return (
    <div className="mt-8 p-5 bg-zinc-900 border border-zinc-800 rounded-2xl">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-semibold text-zinc-200 flex items-center gap-2">
          <span className="text-tidal">Tidal</span> Playlists
          <span className="text-zinc-500 text-sm font-normal">({playlists.length})</span>
        </h2>
        <div className="flex gap-2">
          <button
            onClick={fetchPlaylists}
            className="p-2 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-400 hover:text-zinc-200 transition-colors"
            title="Refresh"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          </button>
          {playlists.length > 0 && (
            <button
              onClick={() => setShowConfirm(true)}
              className="px-3 py-2 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm font-medium hover:bg-red-500/20 transition-colors flex items-center gap-2"
            >
              <Trash2 className="w-4 h-4" />
              Delete All
            </button>
          )}
        </div>
      </div>

      {/* Device code auth banner */}
      {!fullAccess && !linkAuth && (
        <div className="mb-4 p-3 rounded-lg bg-amber-500/10 border border-amber-500/20">
          <p className="text-sm text-amber-300 mb-2">
            Link your Tidal account for full playlist access.
          </p>
          <button
            onClick={startLinkAuth}
            className="px-3 py-1.5 rounded-lg bg-tidal/20 border border-tidal/30 text-tidal text-sm font-medium hover:bg-tidal/30 transition-colors flex items-center gap-2"
          >
            <Link2 className="w-4 h-4" />
            Link Full Access
          </button>
        </div>
      )}

      {/* Device code auth in progress */}
      {linkAuth && (
        <div className="mb-4 p-4 rounded-lg bg-tidal/10 border border-tidal/20">
          <p className="text-sm text-zinc-300 mb-2">
            Open this link and log in to your Tidal account:
          </p>
          <a
            href={linkAuth.verification_uri}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-tidal/20 text-tidal font-mono text-sm hover:bg-tidal/30 transition-colors mb-2"
          >
            {linkAuth.verification_uri}
            <ExternalLink className="w-3.5 h-3.5" />
          </a>
          <div className="flex items-center gap-2 mt-2">
            <Loader2 className="w-4 h-4 text-tidal animate-spin" />
            <span className="text-xs text-zinc-400">Waiting for authorization...</span>
          </div>
        </div>
      )}

      {loading && (
        <div className="text-center py-6">
          <Loader2 className="w-5 h-5 text-zinc-500 animate-spin inline-block" />
        </div>
      )}

      {!loading && playlists.length === 0 && !linkAuth && (
        <p className="text-sm text-zinc-600 text-center py-4">
          {fullAccess ? 'No playlists on Tidal' : 'Link full access to see your playlists'}
        </p>
      )}

      {!loading && playlists.length > 0 && (
        <div className="space-y-1 max-h-[500px] overflow-y-auto scrollbar-thin">
          {playlists.map(p => {
            const isExpanded = expanded === p.id
            const data = trackData[p.id]
            const isLoadingTracks = trackLoading === p.id

            return (
              <div key={p.id} className="rounded-lg border border-transparent hover:border-zinc-800">
                {/* Playlist row */}
                <div
                  className={`flex items-center justify-between p-2.5 rounded-lg cursor-pointer group ${isExpanded ? 'bg-zinc-800/70' : 'hover:bg-zinc-800/50'}`}
                  onClick={() => togglePlaylist(p.id)}
                >
                  <div className="flex items-center gap-3 min-w-0 flex-1">
                    {isExpanded
                      ? <ChevronDown className="w-4 h-4 text-tidal flex-shrink-0" />
                      : <ChevronRight className="w-4 h-4 text-zinc-600 flex-shrink-0" />
                    }
                    <div className="min-w-0 flex-1">
                      <p className="text-sm text-zinc-300 truncate">{p.name}</p>
                      <div className="flex items-center gap-2 mt-0.5">
                        <span className="text-xs text-zinc-600">{p.tracks} tracks</span>
                        {data?.summary && (
                          <div className="flex gap-1">
                            <QBadge tier="MAX" count={data.summary.MAX} />
                            <QBadge tier="LOSSLESS" count={data.summary.LOSSLESS} />
                            <QBadge tier="HIGH" count={data.summary.HIGH} />
                            <QBadge tier="STANDARD" count={data.summary.STANDARD} />
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                  <button
                    onClick={(e) => { e.stopPropagation(); deleteSingle(p.id, p.name) }}
                    className="opacity-0 group-hover:opacity-100 p-1.5 rounded-lg hover:bg-red-500/20 text-zinc-600 hover:text-red-400 transition-all"
                    title="Delete"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>

                {/* Expanded track list */}
                {isExpanded && (
                  <div className="px-3 pb-3">
                    {isLoadingTracks && (
                      <div className="text-center py-4">
                        <Loader2 className="w-4 h-4 text-zinc-500 animate-spin inline-block" />
                        <span className="text-xs text-zinc-500 ml-2">Loading tracks...</span>
                      </div>
                    )}
                    {data?.tracks && (
                      <div className="ml-7 border-l border-zinc-800 pl-3 space-y-0.5 max-h-60 overflow-y-auto scrollbar-thin">
                        {data.tracks.map((t, i) => (
                          <div key={t.id || i} className="flex items-center gap-2 py-1 text-xs">
                            <QDot tier={t.quality} />
                            <span className="text-zinc-400 truncate flex-1">{t.name}</span>
                            <span className="text-zinc-600 truncate max-w-[150px]">{t.artist}</span>
                            <span className="text-zinc-700 tabular-nums">{formatDuration(t.duration)}</span>
                            <span className={`px-1.5 py-0.5 rounded text-[9px] font-medium border ${QUALITY_COLORS[t.quality] || QUALITY_COLORS.STANDARD}`}>
                              {t.quality}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {result && !result.error && (
        <div className="mt-3 p-3 rounded-lg bg-green-500/10 border border-green-500/20 text-sm text-green-400">
          Deleted {result.deleted} of {result.total} playlists.
          {result.errors?.length > 0 && (
            <span className="text-red-400 ml-2">({result.errors.length} failed)</span>
          )}
        </div>
      )}

      {/* Confirmation modal */}
      {showConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm">
          <div className="bg-zinc-900 border border-zinc-800 rounded-2xl shadow-2xl max-w-md w-full mx-4 p-6">
            <div className="flex items-center gap-3 mb-4">
              <AlertTriangle className="w-6 h-6 text-red-400" />
              <h3 className="font-semibold text-zinc-100">Delete All Tidal Playlists</h3>
            </div>
            <p className="text-sm text-zinc-400 mb-4">
              This will permanently delete <strong className="text-zinc-200">{playlists.length} playlists</strong> from
              your Tidal account. This cannot be undone.
            </p>
            <p className="text-sm text-zinc-500 mb-2">
              Type <strong className="text-zinc-300">DELETE</strong> to confirm:
            </p>
            <input
              type="text"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              className="w-full px-3 py-2 bg-zinc-800 border border-zinc-700 rounded-lg text-sm text-zinc-200 placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-red-500/50 mb-4"
              placeholder="Type DELETE"
              autoFocus
            />
            <div className="flex gap-3">
              <button
                onClick={() => { setShowConfirm(false); setConfirmText('') }}
                className="flex-1 py-2.5 bg-zinc-800 hover:bg-zinc-700 rounded-lg text-sm font-medium text-zinc-300 transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={deleteAll}
                disabled={confirmText !== 'DELETE' || deleting}
                className="flex-1 py-2.5 bg-red-600 hover:bg-red-500 disabled:bg-zinc-800 disabled:text-zinc-600 rounded-lg text-sm font-medium text-white transition-colors flex items-center justify-center gap-2"
              >
                {deleting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
                {deleting ? 'Deleting...' : 'Delete All'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
