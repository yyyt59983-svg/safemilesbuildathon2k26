import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'

function fmtDuration(sec) {
  if (sec == null || !Number.isFinite(sec)) return '—'
  const m = Math.round(sec / 60)
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const rem = m % 60
  return `${h}h ${rem}m`
}

function fmtKm(m) {
  if (m == null || !Number.isFinite(m)) return '—'
  return `${(m / 1000).toFixed(1)} km`
}

function PlaceSearchInput({
  label,
  badge,
  badgeClass,
  valueText,
  nodes,
  onSelectPlace,
  onUseMyGps,
  onPickOnMap,
  allowGps = false,
  gpsStatus = 'idle',
  placeholder,
}) {
  const [query, setQuery] = useState(valueText || '')
  const [open, setOpen] = useState(false)
  const [remoteOpts, setRemoteOpts] = useState([])
  const [searching, setSearching] = useState(false)
  const wrapRef = useRef(null)

  useEffect(() => {
    setQuery(valueText || '')
  }, [valueText])

  useEffect(() => {
    const onDocClick = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [])

  const localMatches = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q || q === (valueText || '').toLowerCase()) {
      return nodes.slice(0, 12).map((n) => ({
        id: n.id,
        name: n.name,
        subtitle: `${n.region} · ${n.node_type}`,
        node_id: n.id,
        lat: n.lat,
        lon: n.lon,
        source: 'corridor_node',
      }))
    }
    return nodes
      .filter(
        (n) =>
          n.name.toLowerCase().includes(q) ||
          n.id.toLowerCase().includes(q) ||
          n.region.toLowerCase().includes(q),
      )
      .slice(0, 10)
      .map((n) => ({
        id: n.id,
        name: n.name,
        subtitle: `${n.region} · ${n.node_type}`,
        node_id: n.id,
        lat: n.lat,
        lon: n.lon,
        source: 'corridor_node',
      }))
  }, [nodes, query, valueText])

  useEffect(() => {
    const q = query.trim()
    if (!open || q.length < 2 || q.toLowerCase() === (valueText || '').toLowerCase()) {
      setRemoteOpts([])
      return
    }
    let alive = true
    const id = setTimeout(async () => {
      setSearching(true)
      try {
        const res = await api.routingGeocode(q)
        if (!alive) return
        setRemoteOpts(res.results || [])
      } catch {
        if (alive) setRemoteOpts([])
      } finally {
        if (alive) setSearching(false)
      }
    }, 240)
    return () => {
      alive = false
      clearTimeout(id)
    }
  }, [query, open, valueText])

  const mergedOptions = useMemo(() => {
    const seen = new Set()
    const out = []
    for (const item of [...localMatches, ...remoteOpts]) {
      const k = `${item.node_id}-${item.name}`
      if (!seen.has(k)) {
        seen.add(k)
        out.push(item)
      }
    }
    return out.slice(0, 12)
  }, [localMatches, remoteOpts])

  return (
    <div className="gmaps-input-wrap" ref={wrapRef}>
      <div className={`gmaps-dot ${badgeClass}`}>{badge}</div>
      <div className="gmaps-input-box">
        <span className="gmaps-lbl">{label}</span>
        <input
          type="text"
          value={query}
          placeholder={placeholder}
          onFocus={(e) => {
            setOpen(true)
            e.target.select()
          }}
          onChange={(e) => {
            setQuery(e.target.value)
            setOpen(true)
          }}
        />
      </div>
      <div className="gmaps-input-actions">
        {allowGps && (
          <button
            type="button"
            className={`gmaps-mini-btn ${gpsStatus === 'locked' ? 'gps-on' : ''}`}
            title="Use my live GPS location"
            onClick={() => {
              onUseMyGps?.()
              setOpen(false)
            }}
          >
            ◎
          </button>
        )}
        <button
          type="button"
          className="gmaps-mini-btn"
          title="Choose on map"
          onClick={() => {
            setOpen(false)
            onPickOnMap?.()
          }}
        >
          📍
        </button>
      </div>

      {open && (
        <div className="gmaps-dropdown">
          {allowGps && (
            <button
              type="button"
              className="gmaps-opt gps-opt"
              onClick={() => {
                onUseMyGps?.()
                setOpen(false)
              }}
            >
              <strong>📍 Your Live GPS Location</strong>
              <small>Real-time browser GPS snapped onto road via HMM</small>
            </button>
          )}
          <button
            type="button"
            className="gmaps-opt"
            onClick={() => {
              setOpen(false)
              onPickOnMap?.()
            }}
          >
            <strong>🗺️ Choose on map</strong>
            <small>Tap anywhere on the satellite map to snap to road</small>
          </button>
          {mergedOptions.map((opt) => (
            <button
              key={`${opt.id}-${opt.name}`}
              type="button"
              className="gmaps-opt"
              onClick={() => {
                setQuery(opt.name)
                setOpen(false)
                onSelectPlace(opt)
              }}
            >
              <strong>{opt.name}</strong>
              <small>{opt.subtitle}</small>
            </button>
          ))}
          {searching && <div className="gmaps-opt-note">Searching OSM places…</div>}
          {!searching && mergedOptions.length === 0 && (
            <div className="gmaps-opt-note">No matching road junction found</div>
          )}
        </div>
      )}
    </div>
  )
}

export default function NavigationModal({
  open,
  onClose,
  nodes,
  algorithms,
  srcNode,
  dstNode,
  srcLabel,
  dstLabel,
  onSelectOrigin,
  onSelectDestination,
  onSwapEndpoints,
  onUseMyGpsOrigin,
  onStartMapPick,
  gpsStatus,
  gpsAccuracyM,
  liveGpsEnabled,
  onToggleLiveGps,
  onRetryNetwork,
  multiMethod,
  onChangeMultiMethod,
  departureHour,
  onChangeDepartureHour,
  rainMm,
  onChangeRainMm,
  allPaths,
  selectedRouteIdx,
  onSelectRoute,
  activeAlgorithm,
  weightMode,
  onChangeWeightMode,
  onRunSingleAlgorithm,
  singleResult,
  onRunBenchmark,
  benchmark,
  onRunHmmDemo,
  hmmMatch,
  tunnelClosed,
  onToggleTunnelClosure,
  loading,
  simulating,
  onViewDirections,
  onStartJourney,
}) {
  const [subTab, setSubTab] = useState('paths') // paths | algos | hmm

  if (!open) return null

  const activeRoute = allPaths[selectedRouteIdx] || singleResult
  const hasRoute = Boolean(activeRoute?.geometry?.length >= 2)

  return (
    <div className="overlay" onClick={onClose}>
      <div className="modal nav-modal" onClick={(e) => e.stopPropagation()}>
        <div className="nav-modal-head">
          <div>
            <h2>On-Road Navigation &amp; Routing</h2>
            <p className="sub" style={{ marginBottom: 0 }}>
              {nodes.length} road junctions · {allPaths.length} possible paths
              {gpsStatus === 'locked' && gpsAccuracyM != null
                ? ` · GPS ±${Math.round(gpsAccuracyM)}m`
                : ''}
            </p>
          </div>
          <button type="button" className="close-x" onClick={onClose}>
            ✕
          </button>
        </div>

        <div className="nav-tabs">
          <button
            type="button"
            className={subTab === 'paths' ? 'active' : ''}
            onClick={() => setSubTab('paths')}
          >
            All Paths ({allPaths.length})
          </button>
          <button
            type="button"
            className={subTab === 'algos' ? 'active' : ''}
            onClick={() => setSubTab('algos')}
          >
            18 Algorithms
          </button>
          <button
            type="button"
            className={subTab === 'hmm' ? 'active' : ''}
            onClick={() => setSubTab('hmm')}
          >
            GPS / HMM
          </button>
        </div>

        <div className="gmaps-route-box">
          <div className="gmaps-fields">
            <PlaceSearchInput
              label="From"
              badge="A"
              badgeClass="origin"
              valueText={srcLabel}
              nodes={nodes}
              allowGps
              gpsStatus={gpsStatus}
              placeholder="Type origin, city, or use GPS…"
              onSelectPlace={(opt) => onSelectOrigin(opt)}
              onUseMyGps={onUseMyGpsOrigin}
              onPickOnMap={() => onStartMapPick('src')}
            />
            <PlaceSearchInput
              label="To"
              badge="B"
              badgeClass="dest"
              valueText={dstLabel}
              nodes={nodes}
              placeholder="Type destination (e.g. Pune, Satara)…"
              onSelectPlace={(opt) => onSelectDestination(opt)}
              onPickOnMap={() => onStartMapPick('dst')}
            />
          </div>
          <button
            type="button"
            className="swap-btn vertical"
            title="Swap origin & destination"
            onClick={onSwapEndpoints}
          >
            ⇅
          </button>
        </div>

        {nodes.length === 0 && (
          <div className="offline-banner">
            <span>Backend routing API not reachable on port 8000.</span>
            <button type="button" onClick={onRetryNetwork}>
              Retry
            </button>
          </div>
        )}

        <div className="nav-modal-body">
          {subTab === 'paths' && (
            <>
              <div className="ctrl-row">
                <div className="field" style={{ flex: 1, marginBottom: 0 }}>
                  <label>Multi-Path Algorithm</label>
                  <select value={multiMethod} onChange={(e) => onChangeMultiMethod(e.target.value)}>
                    <option value="all">All Possible Paths (DFS + Yen + Plateau)</option>
                    <option value="yens">Yen&apos;s k-Shortest Loopless</option>
                    <option value="plateau">Plateau / Via-Node Routing</option>
                    <option value="penalty">Penalty Edge-Weight Perturbation</option>
                  </select>
                </div>
              </div>

              <div className="sliders-row">
                <label>
                  Hour: <strong>{String(Math.floor(departureHour)).padStart(2, '0')}:00</strong>
                  <input
                    type="range"
                    min="0"
                    max="23"
                    step="0.5"
                    value={departureHour}
                    onChange={(e) => onChangeDepartureHour(Number(e.target.value))}
                  />
                </label>
                <label>
                  Rain: <strong>{rainMm} mm/h</strong>
                  <input
                    type="range"
                    min="0"
                    max="40"
                    step="2"
                    value={rainMm}
                    onChange={(e) => onChangeRainMm(Number(e.target.value))}
                  />
                </label>
              </div>

              <div className="paths-list">
                {allPaths.map((r, idx) => {
                  const selected = idx === selectedRouteIdx
                  const eta = r.gnn_eta
                  return (
                    <button
                      key={`${idx}-${r.edge_ids.join('-')}`}
                      type="button"
                      className={`path-card ${selected ? 'selected' : ''}`}
                      onClick={() => onSelectRoute(idx)}
                    >
                      <div className="path-card-top">
                        <span className="path-title">
                          #{idx + 1} · {r.metadata?.label || 'Route'}
                        </span>
                        <span className="path-eta">
                          {fmtDuration(eta?.gnn_predicted_eta_s ?? r.duration_s)}
                        </span>
                      </div>
                      <div className="path-card-meta">
                        <span>{fmtKm(r.distance_m)}</span>
                        <span>· {r.edge_ids.length} segs</span>
                        {r.metadata?.toll_cost > 0 && <span>· ₹{r.metadata.toll_cost} toll</span>}
                        {r.metadata?.stretch_ratio > 1 && (
                          <span>· +{Math.round((r.metadata.stretch_ratio - 1) * 100)}% time</span>
                        )}
                        {eta && (
                          <span>
                            · GNN CI {fmtDuration(eta.eta_low_s)}–{fmtDuration(eta.eta_high_s)}
                          </span>
                        )}
                        {r.metadata?.ai_risk && (
                          <span className={`risk-badge ${r.metadata.ai_risk.overall_tier.toLowerCase()}`}>
                            AI Risk {Math.round(r.metadata.ai_risk.peak_risk_score * 100)}% ({r.metadata.ai_risk.overall_tier})
                          </span>
                        )}
                      </div>
                    </button>
                  )
                })}
                {allPaths.length === 0 && (
                  <p className="empty-note">{loading ? 'Computing all road paths…' : 'Select or type Origin and Destination above.'}</p>
                )}
              </div>

              {activeRoute?.instructions?.length > 0 && (
                <div className="turns-box">
                  <h4>Turn-by-Turn On-Road Steps ({activeRoute.instructions.length})</h4>
                  <div className="turns-list">
                    {activeRoute.instructions.map((step) => (
                      <div key={step.step_index} className="turn-row">
                        <span className="turn-num">{step.step_index}</span>
                        <div className="turn-text">
                          <strong>{step.instruction}</strong>
                          <small>
                            {step.road_class} · {fmtKm(step.distance_m)} · {fmtDuration(step.duration_s)}
                          </small>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}

          {subTab === 'algos' && (
            <>
              <div className="ctrl-row">
                <div className="field" style={{ flex: 1, marginBottom: 0 }}>
                  <label>Cost Metric</label>
                  <select value={weightMode} onChange={(e) => onChangeWeightMode(e.target.value)}>
                    <option value="time">Travel Time (seconds)</option>
                    <option value="distance">Shortest Distance (meters)</option>
                    <option value="ev_energy">EV Regen Energy (Signed Negative Weights)</option>
                  </select>
                </div>
                <button
                  type="button"
                  className="bench-btn"
                  disabled={loading}
                  onClick={onRunBenchmark}
                >
                  {loading ? 'Running…' : 'Benchmark All 15'}
                </button>
              </div>

              <div className="algo-chips">
                {algorithms.map((alg) => (
                  <button
                    key={alg.id}
                    type="button"
                    className={`algo-chip ${activeAlgorithm === alg.id ? 'active' : ''}`}
                    onClick={() => onRunSingleAlgorithm(alg.id)}
                  >
                    <strong>{alg.name}</strong>
                    <small>{alg.group}</small>
                  </button>
                ))}
              </div>

              {singleResult && (
                <div className="pricing" style={{ marginTop: 10 }}>
                  Active: <strong>{singleResult.algorithm}</strong> ·{' '}
                  {singleResult.weight_mode === 'ev_energy'
                    ? `${singleResult.cost.toFixed(2)} kWh`
                    : `${fmtKm(singleResult.distance_m)} / ${fmtDuration(singleResult.duration_s)}`}
                  <br />
                  Explored: <strong>{singleResult.explored_nodes}</strong> · Query:{' '}
                  <strong>{singleResult.query_time_ms.toFixed(3)} ms</strong> · Prep:{' '}
                  <strong>{singleResult.preprocessing_time_ms.toFixed(2)} ms</strong>
                </div>
              )}

              {benchmark?.results && (
                <div className="bench-table-wrap">
                  <table className="bench-table">
                    <thead>
                      <tr>
                        <th>Algorithm</th>
                        <th>Explored</th>
                        <th>Query ms</th>
                        <th>Prep ms</th>
                        <th>Opt</th>
                      </tr>
                    </thead>
                    <tbody>
                      {benchmark.results.map((row) => (
                        <tr key={row.algorithm}>
                          <td>{row.algorithm}</td>
                          <td>{row.explored_nodes}</td>
                          <td>{row.query_time_ms.toFixed(3)}</td>
                          <td>{row.preprocessing_time_ms.toFixed(2)}</td>
                          <td>{row.optimal_match === null ? 'dyn' : row.optimal_match ? '✓' : '✗'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}

          {subTab === 'hmm' && (
            <div className="hmm-panel">
              <div className="hmm-card">
                <h4>Real-Time Browser GPS Tracking</h4>
                <p>
                  Streams your device&apos;s live geolocation (`watchPosition`) and snaps noisy coordinates onto the
                  road centerline using HMM + Viterbi map matching.
                </p>
                <button
                  type="button"
                  className={`action-btn ${liveGpsEnabled ? 'danger' : ''}`}
                  onClick={onToggleLiveGps}
                >
                  {liveGpsEnabled ? `Disable Live GPS (${gpsStatus})` : 'Enable Real-Time Live GPS'}
                </button>
              </div>

              <div className="hmm-card">
                <h4>HMM + Viterbi Map Matching Demo</h4>
                <p>
                  Adds synthetic ~85m GPS drift along the active route and snaps noisy coordinates back onto exact
                  road segments using Gaussian emission &amp; network-distance Exponential transitions.
                </p>
                <button type="button" className="action-btn" onClick={onRunHmmDemo}>
                  Run HMM Viterbi Map Match Demo
                </button>
                {hmmMatch && (
                  <div className="pricing" style={{ marginTop: 10 }}>
                    Matched <strong>{hmmMatch.matched_points?.length}</strong> pings across{' '}
                    <strong>{hmmMatch.edge_sequence?.length}</strong> road edges · Mean offset:{' '}
                    <strong>{hmmMatch.mean_gps_snap_offset_m} m</strong> · LogL:{' '}
                    <strong>{hmmMatch.viterbi_log_likelihood}</strong>
                  </div>
                )}
              </div>

              <div className="hmm-card">
                <h4>TDSP &amp; Dynamic Rerouting</h4>
                <p>
                  Simulate a live Bor Ghat Expressway Tunnel closure &amp; incident surge to trigger real-time TDSP
                  detour calculation onto Old NH-48 or Tamhini Ghat.
                </p>
                <button
                  type="button"
                  className={`action-btn ${tunnelClosed ? 'danger' : ''}`}
                  onClick={onToggleTunnelClosure}
                >
                  {tunnelClosed ? 'Reopen Bor Ghat Tunnel' : 'Close Bor Ghat Tunnel & Reroute'}
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="nav-journey-bar">
          <button
            type="button"
            className="nav-btn-dir"
            disabled={loading}
            onClick={() => onViewDirections?.(activeRoute)}
          >
            🧭 Directions
          </button>
          <button
            type="button"
            className={`nav-btn-start ${simulating ? 'running' : ''} ${!hasRoute ? 'muted' : ''}`}
            disabled={loading}
            onClick={() => onStartJourney?.(activeRoute)}
          >
            {simulating ? '■ Stop Journey' : '▶ Start Journey'}
          </button>
        </div>
      </div>
    </div>
  )
}
