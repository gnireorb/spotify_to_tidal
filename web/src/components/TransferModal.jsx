import { useState, useEffect } from 'react'
import { X, CheckCircle2, AlertCircle, Loader2 } from 'lucide-react'
import QualityBadge from './QualityBadge'

export default function TransferModal({ taskId, playlistName, onComplete, onClose, result: initialResult, queueTotal = 1, queueCurrent = 1 }) {
  const [data, setData] = useState(initialResult || null)

  // Reset data when taskId changes (next item in queue)
  useEffect(() => {
    if (taskId) setData(null)
  }, [taskId])

  useEffect(() => {
    if (!taskId || initialResult) return

    const poll = setInterval(async () => {
      try {
        const res = await fetch(`/api/transfer/${taskId}`)
        const d = await res.json()
        setData(d)
        if (d.status === 'done' || d.status === 'error') {
          clearInterval(poll)
          if (onComplete) onComplete(d)
        }
      } catch (e) {
        console.error('Poll error', e)
      }
    }, 600)

    return () => clearInterval(poll)
  }, [taskId, initialResult, onComplete])

  const isLoading = !data || data.status === 'running'
  const isDone = data?.status === 'done'
  const isError = data?.status === 'error'
  const pct = data?.total_tracks > 0
    ? Math.round((data.processed_tracks / data.total_tracks) * 100)
    : 0
  const matchPct = data?.total_tracks > 0
    ? Math.round((data.matched_tracks / data.total_tracks) * 100)
    : 0

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm">
      <div className="bg-zinc-900 border border-zinc-800 rounded-2xl shadow-2xl max-w-lg w-full mx-4 overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-6 pt-5 pb-3">
          <div className="flex items-center gap-3">
            {isLoading && <Loader2 className="w-5 h-5 text-tidal animate-spin" />}
            {isDone && <CheckCircle2 className="w-5 h-5 text-green-400" />}
            {isError && <AlertCircle className="w-5 h-5 text-red-400" />}
            <div>
              <h3 className="font-semibold text-zinc-100 truncate max-w-[280px]">
                {playlistName || data?.playlist_name}
              </h3>
              {queueTotal > 1 && (
                <p className="text-xs text-zinc-500 mt-0.5">Playlist {queueCurrent} of {queueTotal}</p>
              )}
            </div>
          </div>
          {(isDone || isError || initialResult) && (
            <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-zinc-800 text-zinc-500 hover:text-zinc-300 transition-colors">
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        <div className="px-6 pb-6 space-y-5">
          {/* Progress bar */}
          {isLoading && (
            <div>
              <div className="flex justify-between text-xs text-zinc-500 mb-1.5">
                <span>Processing tracks...</span>
                <span>{data?.processed_tracks || 0} / {data?.total_tracks || '?'}</span>
              </div>
              <div className="h-2 bg-zinc-800 rounded-full overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-tidal/80 to-tidal rounded-full transition-all duration-300"
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          )}

          {/* Stats */}
          {data && data.total_tracks > 0 && (
            <div className="grid grid-cols-3 gap-3">
              <StatBlock label="Total" value={data.total_tracks} />
              <StatBlock label="Matched" value={data.matched_tracks} accent="text-green-400" />
              <StatBlock label="Unmatched" value={data.unmatched_tracks} accent="text-red-400" />
            </div>
          )}

          {/* Quality */}
          {data?.quality && (data.quality.MAX > 0 || data.quality.HIGH > 0 || data.quality.STANDARD > 0) && (
            <div>
              <p className="text-xs text-zinc-500 mb-2 font-medium uppercase tracking-wider">Quality Breakdown</p>
              <div className="flex gap-2 flex-wrap">
                <QualityBadge tier="MAX" count={data.quality.MAX} />
                <QualityBadge tier="HIGH" count={data.quality.HIGH} />
                <QualityBadge tier="STANDARD" count={data.quality.STANDARD} />
              </div>
              {isDone && data.matched_tracks > 0 && (
                <div className="mt-3 h-2 bg-zinc-800 rounded-full overflow-hidden flex">
                  {data.quality.MAX > 0 && (
                    <div
                      className="h-full bg-amber-500"
                      style={{ width: `${(data.quality.MAX / data.matched_tracks) * 100}%` }}
                      title={`MAX: ${data.quality.MAX}`}
                    />
                  )}
                  {data.quality.HIGH > 0 && (
                    <div
                      className="h-full bg-cyan-500"
                      style={{ width: `${(data.quality.HIGH / data.matched_tracks) * 100}%` }}
                      title={`HIGH: ${data.quality.HIGH}`}
                    />
                  )}
                  {data.quality.STANDARD > 0 && (
                    <div
                      className="h-full bg-zinc-500"
                      style={{ width: `${(data.quality.STANDARD / data.matched_tracks) * 100}%` }}
                      title={`STANDARD: ${data.quality.STANDARD}`}
                    />
                  )}
                </div>
              )}
            </div>
          )}

          {/* Match rate */}
          {isDone && data.total_tracks > 0 && (
            <div className="text-center py-2">
              <span className="text-3xl font-bold text-zinc-100">{matchPct}%</span>
              <span className="text-zinc-500 text-sm ml-2">match rate</span>
            </div>
          )}

          {/* Unmatched */}
          {isDone && data.unmatched_list?.length > 0 && (
            <div>
              <p className="text-xs text-zinc-500 mb-2 font-medium uppercase tracking-wider">
                Unmatched Tracks ({data.unmatched_list.length})
              </p>
              <div className="max-h-36 overflow-y-auto scrollbar-thin space-y-1">
                {data.unmatched_list.map((t, i) => (
                  <p key={i} className="text-xs text-zinc-500 truncate">
                    <span className="text-zinc-400">{t.name}</span> — {t.artists}
                  </p>
                ))}
              </div>
            </div>
          )}

          {/* Error */}
          {isError && (
            <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20">
              <p className="text-sm text-red-400">{data.error}</p>
            </div>
          )}

          {/* Done action */}
          {(isDone || initialResult) && (
            <button
              onClick={onClose}
              className="w-full py-2.5 bg-zinc-800 hover:bg-zinc-700 rounded-lg text-sm font-medium text-zinc-200 transition-colors"
            >
              Close
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

function StatBlock({ label, value, accent = 'text-zinc-100' }) {
  return (
    <div className="text-center p-3 bg-zinc-800/50 rounded-xl">
      <p className={`text-xl font-bold ${accent}`}>{value}</p>
      <p className="text-xs text-zinc-500 mt-0.5">{label}</p>
    </div>
  )
}
