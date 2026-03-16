import { CheckCircle2, Circle, LogOut } from 'lucide-react'

function ServiceCard({ name, color, connected, user, authUrl, onDisconnect }) {
  return (
    <div className={`flex items-center justify-between p-4 rounded-xl border ${
      connected ? 'bg-zinc-900/50 border-zinc-700' : 'bg-zinc-900 border-zinc-800'
    }`}>
      <div className="flex items-center gap-3">
        {connected ? (
          <CheckCircle2 className={`w-5 h-5`} style={{ color }} />
        ) : (
          <Circle className="w-5 h-5 text-zinc-600" />
        )}
        <div>
          <span className="font-semibold" style={{ color }}>{name}</span>
          {connected && user && (
            <p className="text-sm text-zinc-500">{user}</p>
          )}
        </div>
      </div>
      {connected ? (
        <button
          onClick={onDisconnect}
          className="text-zinc-500 hover:text-zinc-300 transition-colors p-2 rounded-lg hover:bg-zinc-800"
          title="Disconnect"
        >
          <LogOut className="w-4 h-4" />
        </button>
      ) : (
        <a
          href={authUrl}
          className="px-4 py-2 rounded-lg font-medium text-sm transition-all hover:scale-105"
          style={{ backgroundColor: color, color: '#000' }}
        >
          Connect
        </a>
      )}
    </div>
  )
}

export default function ConnectPanel({ status }) {
  const disconnect = async (service) => {
    await fetch(`/api/disconnect/${service}`, { method: 'POST' })
    window.location.reload()
  }

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
      <ServiceCard
        name="Spotify"
        color="#1DB954"
        connected={status.spotify.connected}
        user={status.spotify.user}
        authUrl="http://127.0.0.1:8000/api/auth/spotify"
        onDisconnect={() => disconnect('spotify')}
      />
      <ServiceCard
        name="Tidal"
        color="#00FFFF"
        connected={status.tidal.connected}
        authUrl="http://127.0.0.1:8000/api/auth/tidal"
        onDisconnect={() => disconnect('tidal')}
      />
    </div>
  )
}
