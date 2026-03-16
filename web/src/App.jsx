import { useState, useEffect, useCallback, useRef } from 'react'
import Header from './components/Header'
import ConnectPanel from './components/ConnectPanel'
import PlaylistGrid from './components/PlaylistGrid'
import TransferModal from './components/TransferModal'
import TidalManager from './components/TidalManager'

const API = ''

export default function App() {
  const [status, setStatus] = useState({ spotify: { connected: false }, tidal: { connected: false } })
  const [playlists, setPlaylists] = useState([])
  const [loading, setLoading] = useState(false)
  const [transferring, setTransferring] = useState(null) // { taskId, playlistName }
  const [transferResult, setTransferResult] = useState(null)
  const [history, setHistory] = useState([])
  // Queue for batch transfers: [{ id, name }, ...]
  const [transferQueue, setTransferQueue] = useState([])
  const [queueIndex, setQueueIndex] = useState(0)
  const queueRef = useRef({ queue: [], index: 0 })

  const fetchStatus = useCallback(async () => {
    try {
      const res = await fetch(`${API}/api/status`)
      const data = await res.json()
      setStatus(data)
    } catch (e) { console.error('Status fetch failed', e) }
  }, [])

  const fetchPlaylists = useCallback(async () => {
    setLoading(true)
    try {
      const res = await fetch(`${API}/api/playlists`)
      const data = await res.json()
      if (Array.isArray(data)) setPlaylists(data)
    } catch (e) { console.error('Playlist fetch failed', e) }
    setLoading(false)
  }, [])

  const fetchHistory = useCallback(async () => {
    try {
      const res = await fetch(`${API}/api/transfers`)
      const data = await res.json()
      if (Array.isArray(data)) setHistory(data)
    } catch (e) {}
  }, [])

  useEffect(() => {
    fetchStatus()
    const params = new URLSearchParams(window.location.search)
    if (params.has('spotify') || params.has('tidal') || params.has('error')) {
      window.history.replaceState({}, '', '/')
      fetchStatus()
    }
    const onFullConnected = () => fetchStatus()
    window.addEventListener('tidal-full-connected', onFullConnected)
    return () => window.removeEventListener('tidal-full-connected', onFullConnected)
  }, [fetchStatus])

  useEffect(() => {
    if (status.spotify.connected) fetchPlaylists()
    if (status.spotify.connected && status.tidal.connected) fetchHistory()
  }, [status, fetchPlaylists, fetchHistory])

  // Start a single transfer and show the modal
  const kickOffTransfer = async (playlistId, playlistName) => {
    const res = await fetch(`${API}/api/transfer`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ playlist_id: playlistId, playlist_name: playlistName }),
    })
    const data = await res.json()
    setTransferring({ taskId: data.task_id, playlistName })
    setTransferResult(null)
  }

  // Called from PlaylistGrid for a single playlist
  const startTransfer = (playlistId, playlistName) => {
    setTransferQueue([{ id: playlistId, name: playlistName }])
    setQueueIndex(0)
    queueRef.current = { queue: [{ id: playlistId, name: playlistName }], index: 0 }
    kickOffTransfer(playlistId, playlistName)
  }

  // Called from PlaylistGrid for batch (multiple selected)
  const startBatchTransfer = (items) => {
    if (items.length === 0) return
    setTransferQueue(items)
    setQueueIndex(0)
    queueRef.current = { queue: items, index: 0 }
    kickOffTransfer(items[0].id, items[0].name)
  }

  const onTransferComplete = (result) => {
    setTransferring(null)
    fetchHistory()

    const { queue, index } = queueRef.current
    const nextIndex = index + 1

    if (nextIndex < queue.length) {
      // More in queue — auto-start next
      setQueueIndex(nextIndex)
      queueRef.current.index = nextIndex
      const next = queue[nextIndex]
      kickOffTransfer(next.id, next.name)
    } else {
      // Queue done
      setTransferResult(result)
      setTransferQueue([])
      setQueueIndex(0)
      queueRef.current = { queue: [], index: 0 }
    }
  }

  const cancelQueue = () => {
    setTransferring(null)
    setTransferQueue([])
    setQueueIndex(0)
    queueRef.current = { queue: [], index: 0 }
  }

  const bothConnected = status.spotify.connected && status.tidal.connected

  return (
    <div className="min-h-screen">
      <Header />
      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <ConnectPanel status={status} />

        {status.spotify.connected && !status.tidal.connected && (
          <div className="mt-6 p-4 rounded-lg bg-zinc-900 border border-zinc-800 text-zinc-400 text-center">
            Connect Tidal to start syncing playlists
          </div>
        )}

        {bothConnected && (
          <>
            {loading ? (
              <div className="mt-8 text-center text-zinc-500">
                <div className="inline-block w-6 h-6 border-2 border-zinc-600 border-t-tidal rounded-full animate-spin" />
                <p className="mt-2">Loading playlists...</p>
              </div>
            ) : (
              <PlaylistGrid
                playlists={playlists}
                onTransfer={startTransfer}
                onBatchTransfer={startBatchTransfer}
                history={history}
              />
            )}
          </>
        )}

        {transferring && (
          <TransferModal
            taskId={transferring.taskId}
            playlistName={transferring.playlistName}
            onComplete={onTransferComplete}
            onClose={cancelQueue}
            queueTotal={transferQueue.length}
            queueCurrent={queueIndex + 1}
          />
        )}

        {transferResult && (
          <TransferModal
            result={transferResult}
            playlistName={transferResult.playlist_name || ''}
            onClose={() => setTransferResult(null)}
          />
        )}

        {status.tidal.connected && <TidalManager fullAccess={status.tidal.fullAccess} />}
      </main>
    </div>
  )
}
