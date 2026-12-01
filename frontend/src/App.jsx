import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, loadCorridorCache, saveCorridorCache } from './api'
import NavigationModal from './components/NavigationModal'
import SafeMap from './components/SafeMap'
import { useRealtimeGps } from './hooks/useRealtimeGps'
import { useVigilance } from './hooks/useVigilance'
import { createSimulator } from './simulation'
import { speak } from './voice'

const START = {
  longitude: 77.5946,
  latitude: 12.9716,
  zoom: 10.6,
  pitch: 0,
  bearing: 0,
}

const SHOP_CATS = [
  { id: 'NEARBY', label: 'Nearby', emoji: '📍' },
  { id: 'PUNCTURE', label: 'Roadside', emoji: '🛠️' },
  { id: 'MECHANIC', label: 'Mechanic', emoji: '🔧' },
  { id: 'CRANE', label: 'Crane', emoji: '🚛' },
  { id: 'CLINIC', label: 'Hospital', emoji: '🏥' },
]

function fmtDist(m) {
  if (m == null) return '—'
  if (m < 1000) return `${Math.round(m)} m`
  return `${(m / 1000).toFixed(1)} km`
}

function IconMenu() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M4 7h16M4 12h16M4 17h16" strokeLinecap="round" />
    </svg>
  )
}

function IconHome() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M4 10.5L12 4l8 6.5V20a1 1 0 0 1-1 1h-5v-6H10v6H5a1 1 0 0 1-1-1v-9.5z" strokeLinejoin="round" />
    </svg>
  )
}

function IconPeople() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <circle cx="9" cy="8" r="3" />
      <circle cx="16" cy="9" r="2.5" />
      <path d="M3 19c0-2.5 2.5-4.5 6-4.5s6 2 6 4.5" />
      <path d="M14 19c.3-1.8 1.8-3.2 4-3.5" />
    </svg>
  )
}

function IconHospital() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <rect x="4" y="3" width="16" height="18" rx="2" />
      <path d="M12 8v8M8 12h8" strokeLinecap="round" />
    </svg>
  )
}

function IconGear() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" strokeLinecap="round" />
    </svg>
  )
}

function IconSearch() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <circle cx="11" cy="11" r="7" />
      <path d="M20 20l-3.5-3.5" strokeLinecap="round" />
    </svg>
  )
}

function IconWarn() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor">
      <path d="M12 3L2 21h20L12 3zm0 6l5.5 10h-11L12 9zm-1 3h2v4h-2v-4zm0 5h2v2h-2v-2z" />
    </svg>
  )
}

function IconRain() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M7 16a5 5 0 1 1 1.5-9.7A6 6 0 0 1 20 10a4 4 0 0 1-1 7.8" />
      <path d="M8 19v2M12 18v3M16 19v2" strokeLinecap="round" />
    </svg>
  )
}

function IconLayers() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M12 3l9 5-9 5-9-5 9-5z" />
      <path d="M3 13l9 5 9-5M3 18l9 5 9-5" />
    </svg>
  )
}

function IconLocate() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v3M12 19v3M2 12h3M19 12h3" strokeLinecap="round" />
    </svg>
  )
}

function IconEye() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  )
}

function IconPlay() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
      <path d="M8 5v14l11-7z" />
    </svg>
  )
}

export default function App() {
  const [tab, setTab] = useState('home')
  const [menuOpen, setMenuOpen] = useState(false)
  const [mapMode, setMapMode] = useState('satellite')
  const [shopFilter, setShopFilter] = useState('NEARBY')
  const [viewState, setViewState] = useState(START)
  const [vehicle, setVehicle] = useState({
    longitude: START.longitude,
    latitude: START.latitude,
    heading: 120,
    speedMps: 0,
    speedKmh: 0,
  })
  const [hazards, setHazards] = useState([])
  const [merchants, setMerchants] = useState([])
  const [pois, setPois] = useState([])
  const [online, setOnline] = useState(true)
  const [simulating, setSimulating] = useState(false)
  const [vigilanceOn, setVigilanceOn] = useState(false)
  const [simFatigue, setSimFatigue] = useState(false)
  const [selectedHazard, setSelectedHazard] = useState(null)
  const [toast, setToast] = useState(null)
  const [sosOpen, setSosOpen] = useState(false)
  const [weather, setWeather] = useState(null)
  const [sosForm, setSosForm] = useState({
    vehicle_model: 'Tata Prima 5530',
    diagnostic_code: 'PUNCTURE',
    service_domain: 'PUNCTURE',
  })
  const [sosPreview, setSosPreview] = useState([])
  const [triggerR, setTriggerR] = useState(250)
  const [navOpen, setNavOpen] = useState(false)
  const [roadNodes, setRoadNodes] = useState([])
  const [roadEdges, setRoadEdges] = useState([])
  const [algorithms, setAlgorithms] = useState([])
  const [srcNode, setSrcNode] = useState('')
  const [dstNode, setDstNode] = useState('')
  const [srcCustomLabel, setSrcCustomLabel] = useState('')
  const [dstCustomLabel, setDstCustomLabel] = useState('')
  const [mapPickMode, setMapPickMode] = useState(null) // 'src' | 'dst' | null
  const [liveGpsEnabled, setLiveGpsEnabled] = useState(true)
  const [useGpsAsOrigin, setUseGpsAsOrigin] = useState(true)
  const [multiMethod, setMultiMethod] = useState('all')
  const [departureHour, setDepartureHour] = useState(9.0)
  const [rainMm, setRainMm] = useState(0)
  const [allPaths, setAllPaths] = useState([])
  const [selectedRouteIdx, setSelectedRouteIdx] = useState(0)
  const [activeAlgorithm, setActiveAlgorithm] = useState('astar')
  const [weightMode, setWeightMode] = useState('time')
  const [singleResult, setSingleResult] = useState(null)
  const [benchmark, setBenchmark] = useState(null)
  const [hmmMatch, setHmmMatch] = useState(null)
  const [tunnelClosed, setTunnelClosed] = useState(false)
  const [navLoading, setNavLoading] = useState(false)
  const announced = useRef(new Set())
  const announcedTurn = useRef(-1)
  const lastVigilanceSpeak = useRef(0)
  const simRef = useRef(null)
  const followRef = useRef(true)
  const vehicleRef = useRef(vehicle)
  vehicleRef.current = vehicle

  const closedEdges = useMemo(
    () => (tunnelClosed ? ['expy_khopoli_bortun_fwd', 'expy_bortun_lonavala_fwd'] : []),
    [tunnelClosed],
  )

  const vigilance = useVigilance({ enabled: vigilanceOn, simulateFatigue: simFatigue })

  const gps = useRealtimeGps({
    enabled: liveGpsEnabled && !simulating,
    onGpsUpdate: useCallback(
      (pos) => {
        if (simulating) return
        setVehicle((prev) => ({
          ...prev,
          longitude: pos.longitude,
          latitude: pos.latitude,
          heading: pos.heading || prev.heading,
          speedMps: pos.speedMps,
          speedKmh: pos.speedKmh,
          accuracyM: pos.accuracyM,
        }))
        if (followRef.current) {
          setViewState((vs) => ({
            ...vs,
            longitude: pos.longitude,
            latitude: pos.latitude,
          }))
        }
        if (useGpsAsOrigin && pos.snapped?.node_id) {
          if (pos.snapped.node_id !== srcNode) {
            setSrcNode(pos.snapped.node_id)
          }
          setSrcCustomLabel(`My GPS (${pos.snapped.road_name})`)
        }
      },
      [simulating, useGpsAsOrigin, srcNode],
    ),
  })

  const showToast = useCallback((text, type = 'ok') => {
    setToast({ text, type })
    setTimeout(() => setToast(null), 4000)
  }, [])

  const refreshSpatial = useCallback(
    async (pos) => {
      const body = {
        latitude: pos.latitude,
        longitude: pos.longitude,
        speed_mps: pos.speedMps || 0,
        heading_deg: pos.heading || 0,
        radius_km: 40,
      }
      try {
        const [h, m, p, tr, allH, allM] = await Promise.all([
          api.hazardsNearby(body),
          api.merchantsNearby(body, false),
          api.poisNearby(body),
          api.triggerRadius(pos.speedMps || 0),
          api.hazards(),
          api.merchants(),
        ])
        const hMap = Object.fromEntries(h.map((x) => [x.id, x]))
        const mMap = Object.fromEntries(m.map((x) => [x.id, x]))
        setHazards(allH.map((x) => (hMap[x.id] ? hMap[x.id] : { ...x, approaching: false })))
        setMerchants(allM.map((x) => (mMap[x.id] ? mMap[x.id] : { ...x })))
        setPois(p)
        setTriggerR(tr.trigger_radius_m)
        setOnline(true)

        for (const hz of h.filter((x) => x.approaching)) {
          if (!announced.current.has(hz.id)) {
            announced.current.add(hz.id)
            speak(hz.voice_script, 'hazard')
            setSelectedHazard(hz)
            showToast(hz.voice_script, 'warn')
          }
        }
      } catch {
        setOnline(false)
        const cached = loadCorridorCache()
        if (cached) {
          setHazards(cached.hazards || [])
          setMerchants(cached.merchants || [])
          setPois(cached.pois || [])
          showToast('Offline — corridor cache', 'warn')
        }
      }
    },
    [showToast],
  )

  const loadAllPaths = useCallback(
    async (src = srcNode, dst = dstNode, method = multiMethod, hr = departureHour, rain = rainMm, closed = closedEdges) => {
      if (!src || !dst) {
        setAllPaths([])
        setSingleResult(null)
        return
      }
      setNavLoading(true)
      try {
        const res = await api.routingAllPaths({
          src,
          dst,
          method,
          max_paths: 15,
          max_stretch: 1.9,
          departure_hour: hr,
          rain_mm_hr: rain,
          use_gnn: true,
          closed_edges: closed,
        })
        setAllPaths(res.paths || [])
        setSelectedRouteIdx(0)
        setSingleResult(null)
      } catch (e) {
        showToast(e.message || 'Routing failed', 'danger')
      } finally {
        setNavLoading(false)
      }
    },
    [srcNode, dstNode, multiMethod, departureHour, rainMm, closedEdges, showToast],
  )

  const loadRoutingNetwork = useCallback(async () => {
    try {
      const net = await api.routingNetwork()
      setRoadNodes(net.nodes || [])
      setRoadEdges(net.edges || [])
      setAlgorithms(net.algorithms || [])
      setOnline(true)
      if (srcNode && dstNode) {
        await loadAllPaths(srcNode, dstNode, multiMethod, departureHour, rainMm, closedEdges)
      }
    } catch (e) {
      showToast(`Routing engine unreachable: ${e.message || 'Start backend on port 8000'}`, 'danger')
    }
  }, [srcNode, dstNode, multiMethod, departureHour, rainMm, closedEdges, loadAllPaths, showToast])

  useEffect(() => {
    let alive = true
    ;(async () => {
      try {
        const [allH, allM, nearby] = await Promise.all([
          api.hazards(),
          api.merchants(),
          api.hazardsNearby({
            latitude: vehicle.latitude,
            longitude: vehicle.longitude,
            speed_mps: 0,
            heading_deg: vehicle.heading || 0,
            radius_km: 40,
          }),
        ])
        if (!alive) return
        const nearMap = Object.fromEntries(nearby.map((x) => [x.id, x]))
        setHazards(allH.map((x) => nearMap[x.id] || { ...x, approaching: false }))
        setMerchants(allM)
        await refreshSpatial(vehicle)
        api.weather(vehicle.latitude, vehicle.longitude).then(setWeather).catch(() => {})
      } catch (e) {
        if (!alive) return
        showToast(String(e.message || e), 'danger')
      }
      if (alive) {
        await loadRoutingNetwork()
      }
    })()
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Recompute all paths when origin, destination, method, hour, rain, or closures change
  const firstMount = useRef(true)
  useEffect(() => {
    if (firstMount.current) {
      firstMount.current = false
      return
    }
    loadAllPaths(srcNode, dstNode, multiMethod, departureHour, rainMm, closedEdges)
  }, [srcNode, dstNode, multiMethod, departureHour, rainMm, closedEdges, loadAllPaths])

  const activeRoute = singleResult || allPaths[selectedRouteIdx] || null
  const activeRouteKey = activeRoute ? (activeRoute.edge_ids || []).join(',') : 'none'
  const activeRouteCoords = activeRoute?.geometry?.length > 1 ? activeRoute.geometry : []

  // Keep running simulator synced only when the selected route actually changes
  useEffect(() => {
    if (simRef.current && activeRouteCoords?.length > 1) {
      simRef.current.setRoute(activeRouteCoords)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeRouteKey])

  useEffect(() => {
    if (!simulating) return
    const id = setInterval(() => refreshSpatial(vehicleRef.current), 2000)
    return () => clearInterval(id)
  }, [simulating, refreshSpatial])

  useEffect(() => {
    if (!vigilanceOn || vigilance.level < 1) return
    const now = Date.now()
    if (now - lastVigilanceSpeak.current < 8000) return
    lastVigilanceSpeak.current = now
    speak(vigilance.message, vigilance.level >= 2 ? 'critical' : 'hazard')
    showToast(vigilance.message, vigilance.level >= 2 ? 'danger' : 'warn')
  }, [vigilance.level, vigilance.message, vigilanceOn, showToast])

  // Compute current upcoming turn maneuver based on vehicle progress
  const currentTurn = useMemo(() => {
    const steps = activeRoute?.instructions
    if (!steps?.length) return null
    const traveled = vehicle.traveledM || 0
    let acc = 0
    for (let i = 0; i < steps.length; i++) {
      acc += steps[i].distance_m || 0
      if (traveled <= acc || i === steps.length - 1) {
        return { step: steps[i], distToEndM: Math.max(0, acc - traveled) }
      }
    }
    return { step: steps[0], distToEndM: steps[0].distance_m }
  }, [activeRoute, vehicle.traveledM])

  useEffect(() => {
    if (!simulating || !currentTurn?.step) return
    const idx = currentTurn.step.step_index
    if (idx !== announcedTurn.current) {
      announcedTurn.current = idx
      speak(currentTurn.step.instruction, 'info')
    }
  }, [simulating, currentTurn])

  const runSingleAlgorithm = async (algId) => {
    setActiveAlgorithm(algId)
    if (!srcNode || !dstNode) {
      showToast('Select Origin (A) and Destination (B) first', 'warn')
      return
    }
    setNavLoading(true)
    try {
      const res = await api.routingSolve({
        src: srcNode,
        dst: dstNode,
        algorithm: algId,
        weight_mode: weightMode,
        departure_hour: departureHour,
        rain_mm_hr: rainMm,
        use_gnn: algId === 'gnn_weighted',
        closed_edges: closedEdges,
      })
      setSingleResult({ ...res, weight_mode: weightMode })
      showToast(`${algId}: ${(res.distance_m / 1000).toFixed(1)} km in ${res.query_time_ms.toFixed(2)} ms`, 'ok')
    } catch (e) {
      showToast(e.message, 'danger')
    } finally {
      setNavLoading(false)
    }
  }

  const runBenchmark = async () => {
    if (!srcNode || !dstNode) {
      showToast('Select Origin (A) and Destination (B) first', 'warn')
      return
    }
    setNavLoading(true)
    try {
      const res = await api.routingBenchmark({ src: srcNode, dst: dstNode })
      setBenchmark(res)
      showToast(`Benchmarked ${res.results.length} algorithms`, 'ok')
    } catch (e) {
      showToast(e.message, 'danger')
    } finally {
      setNavLoading(false)
    }
  }

  const runHmmDemo = async () => {
    const geom = activeRouteCoords
    if (!geom || geom.length < 2) {
      showToast('Select a route first to run HMM trace matching', 'warn')
      return
    }
    const step = Math.max(1, Math.floor(geom.length / 10))
    const noisy = []
    for (let i = 0; i < geom.length; i += step) {
      const [lon, lat] = geom[i]
      // Deterministic-like synthetic ~85m GPS drift
      const dLat = Math.sin(i * 1.9) * 0.00075
      const dLon = Math.cos(i * 2.3) * 0.00075
      noisy.push([lat + dLat, lon + dLon])
    }
    try {
      const res = await api.routingMapMatch(noisy)
      setHmmMatch(res)
      showToast(`HMM Viterbi matched ${res.matched_points.length} GPS pings (${res.mean_gps_snap_offset_m}m avg)`, 'ok')
    } catch (e) {
      showToast(e.message, 'danger')
    }
  }

  const toggleTunnelClosure = async () => {
    const nextClosed = !tunnelClosed
    setTunnelClosed(nextClosed)
    const nextEdges = nextClosed ? ['expy_khopoli_bortun_fwd', 'expy_bortun_lonavala_fwd'] : []
    try {
      const rr = await api.routingReroute({
        current_lat: vehicle.latitude,
        current_lon: vehicle.longitude,
        dst: dstNode,
        departure_hour: departureHour,
        rain_mm_hr: rainMm,
        closed_edges: nextEdges,
      })
      if (rr.route?.found) {
        setSingleResult(rr.route)
        const msg = nextClosed
          ? `Bor Ghat Tunnel closed — TDSP rerouted via ${rr.route.instructions?.[0]?.road_name || 'alternate road'}`
          : 'Bor Ghat Tunnel reopened — Expressway route restored'
        speak(msg, nextClosed ? 'hazard' : 'info')
        showToast(msg, nextClosed ? 'warn' : 'ok')
      }
    } catch (e) {
      showToast(e.message, 'danger')
    }
  }

  const handleMapClick = async ({ lat, lon }) => {
    try {
      const snapped = await api.routingSnap(lat, lon)
      const pickedId = snapped.node_id
      if (!pickedId) return

      if (mapPickMode === 'src') {
        setUseGpsAsOrigin(false)
        setSrcNode(pickedId)
        setSrcCustomLabel(`${snapped.node_name} (${snapped.road_name})`)
        setMapPickMode(null)
        setNavOpen(true)
        showToast(`Origin snapped to ${snapped.road_name} (${snapped.offset_m}m)`, 'ok')
      } else {
        if (!srcNode) {
          const originSnap = gps.snappedInfo?.node_id
            ? { node_id: gps.snappedInfo.node_id, road_name: gps.snappedInfo.road_name }
            : await api.routingSnap(vehicle.latitude, vehicle.longitude)
          if (originSnap?.node_id) {
            setSrcNode(originSnap.node_id)
            setSrcCustomLabel(`My GPS (${originSnap.road_name})`)
          }
        }
        setDstNode(pickedId)
        setDstCustomLabel(`${snapped.node_name} (${snapped.road_name})`)
        if (mapPickMode === 'dst') {
          setMapPickMode(null)
          setNavOpen(true)
        }
        showToast(`Destination snapped to ${snapped.road_name} (${snapped.offset_m}m)`, 'ok')
      }
    } catch {
      /* ignore */
    }
  }

  const useMyLiveGpsOrigin = () => {
    setLiveGpsEnabled(true)
    setUseGpsAsOrigin(true)
    gps.requestOnce()
    if (gps.snappedInfo?.node_id) {
      setSrcNode(gps.snappedInfo.node_id)
      setSrcCustomLabel(`My GPS (${gps.snappedInfo.road_name})`)
      showToast(`Origin set to live GPS on ${gps.snappedInfo.road_name}`, 'ok')
    } else {
      setSrcCustomLabel('Acquiring live GPS…')
      showToast('Requesting browser GPS location…', 'ok')
    }
  }

  const startSim = () => {
    if (simRef.current?.running) {
      simRef.current.stop()
      simRef.current = null
      setSimulating(false)
      setVehicle((v) => ({ ...v, speedMps: 0, speedKmh: 0 }))
      return
    }
    if (activeRouteCoords.length < 2) {
      setNavOpen(true)
      showToast('Select Origin & Destination to start on-road navigation', 'warn')
      return
    }
    announced.current.clear()
    announcedTurn.current = -1
    followRef.current = true
    setTab('home')
    const sim = createSimulator({
      speedMps: 25,
      routeCoords: activeRouteCoords,
      onUpdate: (pos) => {
        setVehicle(pos)
        if (followRef.current) {
          setViewState((vs) => ({
            ...vs,
            longitude: pos.longitude,
            latitude: pos.latitude,
            bearing: pos.heading,
            zoom: Math.max(vs.zoom, 13.2),
          }))
        }
      },
    })
    simRef.current = sim
    sim.start()
    setSimulating(true)
    speak('SafeMiles on-road navigation active.', 'info')
  }

  const recenter = () => {
    followRef.current = true
    if (!simulating) {
      setLiveGpsEnabled(true)
      gps.requestOnce()
    }
    setViewState((vs) => ({
      ...vs,
      longitude: vehicle.longitude,
      latitude: vehicle.latitude,
      zoom: 14.5,
    }))
  }

  const openSos = async () => {
    setSosOpen(true)
    setTab('hospital')
    try {
      const list = await api.merchantsNearby(
        {
          latitude: vehicle.latitude,
          longitude: vehicle.longitude,
          speed_mps: 0,
          heading_deg: 0,
          radius_km: 15,
        },
        true,
      )
      setSosPreview(list)
    } catch {
      setSosPreview(merchants.filter((m) => (m.distance_m ?? 1e9) <= 15000).slice(0, 5))
    }
  }

  const submitSos = async () => {
    try {
      const res = await api.sos({
        ...sosForm,
        latitude: vehicle.latitude,
        longitude: vehicle.longitude,
        emergency: true,
        merchant_id: sosPreview[0]?.id,
      })
      speak(res.message, 'critical')
      showToast(res.message, 'ok')
      setSosOpen(false)
    } catch (e) {
      showToast(e.message || 'SOS failed', 'danger')
    }
  }

  const cacheOffline = async () => {
    try {
      const data = await api.corridorCache({
        latitude: vehicle.latitude,
        longitude: vehicle.longitude,
        speed_mps: vehicle.speedMps,
        heading_deg: vehicle.heading,
        radius_km: 40,
      })
      saveCorridorCache(data)
      showToast(`Cached ${data.hazards.length} hazards · ${data.merchants.length} shops`, 'ok')
    } catch (e) {
      showToast(e.message, 'danger')
    }
  }

  const liveTriggerR = Math.max(250, (vehicle.speedMps || 0) * 12)
  const displayTriggerR = simulating ? liveTriggerR : triggerR
  const approaching = useMemo(() => hazards.filter((h) => h.approaching), [hazards])
  const topHazard = approaching[0] || selectedHazard || hazards.find((h) => h.distance_m != null)

  const filteredMerchants = useMemo(() => {
    if (shopFilter === 'NEARBY') return merchants
    return merchants.filter((m) => m.service_domain === shopFilter)
  }, [merchants, shopFilter])

  const clinicCount = merchants.filter((m) => m.service_domain === 'CLINIC').length
  const drowsy = vigilanceOn && vigilance.level >= 2
  const originObj = useMemo(() => roadNodes.find((n) => n.id === srcNode) || null, [roadNodes, srcNode])
  const destObj = useMemo(() => roadNodes.find((n) => n.id === dstNode) || null, [roadNodes, dstNode])

  return (
    <div className="app-shell">
      <header className="app-header">
        <button type="button" className="icon-btn" aria-label="Menu" onClick={() => setMenuOpen(true)}>
          <IconMenu />
        </button>
        <div className="brand-title">
          Safe<span className="miles">Miles</span>
        </div>
        <button
          type="button"
          className="routes-pill-hdr"
          onClick={() => setNavOpen(true)}
          title="All Possible Paths & 18 Routing Algorithms"
        >
          {allPaths.length > 0 ? `${allPaths.length} Paths` : 'Routes'}
        </button>
      </header>

      {toast && <div className={`toast ${toast.type}`}>{toast.text}</div>}

      <div className="stage">
        {vigilanceOn && (
          <div className="vigilance-pane">
            <video ref={vigilance.videoRef} muted playsInline />
            <canvas ref={vigilance.canvasRef} />
            <div className="vigilance-hud">
              <div className={`vig-chip ${vigilance.level >= 2 ? 'danger' : vigilance.level === 1 ? 'warn' : ''}`}>
                EAR <strong>{vigilance.ear.toFixed(2)}</strong>
              </div>
              <div className={`vig-chip ${vigilance.weaving > 5 ? 'warn' : ''}`}>
                Weave <strong>{vigilance.weaving.toFixed(1)}</strong>
              </div>
              <div className="vig-chip">
                L<strong>{vigilance.level}</strong>
              </div>
            </div>
          </div>
        )}

        <div className={`map-pane ${vigilanceOn ? '' : 'full'}`}>
          <div className="map-root">
            <SafeMap
              viewState={viewState}
              onMove={(evt) => {
                followRef.current = false
                setViewState(evt.viewState)
              }}
              vehicle={vehicle}
              hazards={hazards}
              merchants={filteredMerchants}
              pois={pois}
              triggerRadiusM={displayTriggerR}
              selectedId={selectedHazard?.id}
              onSelectHazard={setSelectedHazard}
              routeCoords={activeRouteCoords}
              altRoutes={allPaths}
              selectedRouteIdx={singleResult ? -1 : selectedRouteIdx}
              onSelectRouteIdx={(idx) => {
                setSingleResult(null)
                setSelectedRouteIdx(idx)
                const picked = allPaths[idx]
                if (picked) {
                  showToast(`Switched to #${idx + 1}: ${picked.metadata?.label || 'Route'}`, 'ok')
                }
              }}
              networkEdges={roadEdges}
              closedEdges={closedEdges}
              originNode={originObj}
              destNode={destObj}
              hmmMatch={hmmMatch}
              onMapClick={handleMapClick}
              mapMode={mapMode}
            />
          </div>

          <div className="alert-stack">
            {mapPickMode && (
              <div className="alert-banner turn-hud" style={{ justifyContent: 'space-between' }}>
                <div className="body">
                  <strong>
                    Tap road on map for {mapPickMode === 'src' ? 'Origin (A)' : 'Destination (B)'}
                  </strong>
                  <span>HMM snaps tap directly onto nearest road</span>
                </div>
                <button
                  type="button"
                  style={{ fontSize: '0.78rem', fontWeight: 700, padding: '4px 8px', background: 'rgba(0,0,0,0.25)', borderRadius: 8 }}
                  onClick={() => setMapPickMode(null)}
                >
                  Cancel
                </button>
              </div>
            )}
            {currentTurn?.step && (
              <button
                type="button"
                className="alert-banner turn-hud"
                onClick={() => setNavOpen(true)}
              >
                <div className="ico turn-ico">
                  <span>{currentTurn.step.maneuver.includes('LEFT') ? '↰' : currentTurn.step.maneuver.includes('RIGHT') ? '↱' : currentTurn.step.maneuver === 'ARRIVE' ? '🏁' : '↑'}</span>
                </div>
                <div className="body">
                  <strong>{currentTurn.step.instruction}</strong>
                  <span>
                    {activeRoute?.metadata?.label || activeRoute?.algorithm} ·{' '}
                    {fmtDist(vehicle.remainingM ?? activeRoute?.distance_m)} left
                    {activeRoute?.gnn_eta
                      ? ` · GNN ETA ${Math.round(activeRoute.gnn_eta.gnn_predicted_eta_s / 60)}m`
                      : ''}
                  </span>
                </div>
                <span className="chev">›</span>
              </button>
            )}
            {topHazard && (
              <button
                type="button"
                className={`alert-banner caution ${topHazard.approaching ? 'critical' : ''}`}
                onClick={() => {
                  setSelectedHazard(topHazard)
                  setViewState((vs) => ({
                    ...vs,
                    longitude: topHazard.longitude,
                    latitude: topHazard.latitude,
                    zoom: 14,
                  }))
                }}
              >
                <div className="ico">
                  <IconWarn />
                </div>
                <div className="body">
                  <strong>
                    Caution: {topHazard.title}
                    {topHazard.distance_m != null ? ` · ${fmtDist(topHazard.distance_m)} ahead` : ''}
                  </strong>
                  <span>{topHazard.category.replace('_', ' ')} · regulate speed</span>
                </div>
                <span className="chev">›</span>
              </button>
            )}
            {(weather?.is_hazard || true) && (
              <div className="alert-banner weather">
                <div className="ico">
                  <IconRain />
                </div>
                <div className="body">
                  <strong>
                    {weather?.is_hazard
                      ? 'High Rainfall Detected — Reduce Speed'
                      : 'Corridor weather monitored'}
                  </strong>
                  <span>
                    {weather
                      ? `${weather.precipitation_mm_hr.toFixed(1)} mm/hr · Open-Meteo`
                      : 'Open-Meteo live feed'}
                  </span>
                </div>
                <span className="chev">›</span>
              </div>
            )}
          </div>

          <div className="map-fabs">
            <button
              type="button"
              className={`fab ${vigilanceOn ? 'active' : ''}`}
              title="Edge vigilance"
              onClick={() => setVigilanceOn((v) => !v)}
            >
              <IconEye />
            </button>
            <button
              type="button"
              className={`fab layers ${mapMode.startsWith('satellite') ? 'active' : ''}`}
              title="Toggle map style"
              onClick={() =>
                setMapMode((m) =>
                  m === 'satellite' ? 'satellite-pure' : m === 'satellite-pure' ? 'streets' : 'satellite',
                )
              }
            >
              <IconLayers />
            </button>
            <button
              type="button"
              className={`fab ${simulating ? 'active' : ''}`}
              title="Demo drive"
              onClick={startSim}
            >
              <IconPlay />
            </button>
          </div>

          {(simulating || vehicle.speedKmh > 0) && (
            <div className="nav-chip">
              <div className="arrow">
                <IconPlay />
              </div>
              <div className="meta">
                <strong>Vigilance</strong>
                <span>
                  {Math.round(vehicle.speedKmh)} km/h · R {Math.round(displayTriggerR)} m
                </span>
              </div>
            </div>
          )}

          <button
            type="button"
            className={`fab locate-fab ${gps.status === 'locked' ? 'gps-locked' : ''}`}
            onClick={recenter}
            title={
              gps.status === 'locked'
                ? `Live GPS locked (±${Math.round(gps.accuracyM || 0)}m) · Recenter`
                : 'Acquire live GPS & Recenter'
            }
          >
            <IconLocate />
          </button>

          <button
            type="button"
            className="search-pill"
            onClick={() => setNavOpen(true)}
          >
            <IconSearch />
            <span>
              {allPaths.length > 0
                ? `${allPaths.length} Paths · Algos & Nav`
                : 'Routes, All Paths & Algos'}
            </span>
          </button>

          <div className="zone-legend" title="Hazard zone colors">
            <span className="zl-item"><i className="zl-dot red" />Accident</span>
            <span className="zl-item"><i className="zl-dot yellow" />Ghat</span>
            <span className="zl-item"><i className="zl-dot orange" />Landslide</span>
            <span className="zl-item"><i className="zl-dot gray" />Theft</span>
          </div>

          <div className="attrib-mini">Map data © Google · SafeMiles</div>

          {drowsy && (
            <div className="drowsy-overlay">
              <h2>
                DROWSINESS DETECTED
                <em>PULL OVER &amp; REST</em>
              </h2>
            </div>
          )}
        </div>
      </div>

      <section className="sheet">
        <div className="speed-strip">
          <div className="pill">
            <div className="lbl">Speed</div>
            <div className="val amber">{Math.round(vehicle.speedKmh)}</div>
          </div>
          <div className="pill">
            <div className="lbl">Trigger R</div>
            <div className="val blue">{Math.round(displayTriggerR)}m</div>
          </div>
          <div className="pill" onClick={() => setNavOpen(true)} style={{ cursor: 'pointer' }}>
            <div className="lbl">Paths</div>
            <div className="val green">{allPaths.length || 1}</div>
          </div>
        </div>

        <div className="sheet-head">
          <h3>Nearby shops</h3>
          <button type="button" onClick={openSos}>
            See All
          </button>
        </div>
        <div className="shop-row">
          {SHOP_CATS.map((c) => (
            <button
              key={c.id}
              type="button"
              className={`shop-cat ${shopFilter === c.id ? 'active' : ''}`}
              onClick={() => setShopFilter(c.id)}
            >
              <div className="bubble">{c.emoji}</div>
              <small>{c.label}</small>
            </button>
          ))}
        </div>
      </section>

      <nav className="bottom-nav">
        <button type="button" className={`nav-item ${tab === 'home' ? 'active' : ''}`} onClick={() => setTab('home')}>
          <IconHome />
          Home
        </button>
        <button
          type="button"
          className={`nav-item ${tab === 'routes' ? 'active' : ''}`}
          onClick={() => {
            setTab('routes')
            setNavOpen(true)
          }}
        >
          <IconSearch />
          Paths
        </button>
        <button
          type="button"
          className={`nav-item ${tab === 'proxi' ? 'active' : ''}`}
          onClick={() => {
            setTab('proxi')
            setVigilanceOn(true)
          }}
        >
          <IconPeople />
          Proxi
        </button>
        <button type="button" className={`nav-item ${tab === 'hospital' ? 'active' : ''}`} onClick={openSos}>
          <IconHospital />
          {clinicCount > 0 && <span className="badge">{clinicCount}</span>}
          Hospital
        </button>
      </nav>

      {menuOpen && (
        <div className="drawer" onClick={() => setMenuOpen(false)}>
          <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div className="brand-title" style={{ marginBottom: 8 }}>
              Safe<span className="miles">Miles</span>
            </div>
            <p style={{ color: 'var(--muted)', fontSize: '0.8rem' }}>Edge telematics · v2.4</p>

            <h3>Navigation</h3>
            <button
              type="button"
              className="row"
              onClick={() => {
                setMenuOpen(false)
                setNavOpen(true)
              }}
            >
              All Possible Paths &amp; 18 Algos
            </button>
            <button type="button" className={`row ${tunnelClosed ? 'active' : ''}`} onClick={toggleTunnelClosure}>
              {tunnelClosed ? 'Reopen Bor Ghat Tunnel' : 'Simulate Tunnel Closure (Reroute)'}
            </button>
            <button type="button" className="row" onClick={runHmmDemo}>
              Run HMM Viterbi Map Match
            </button>

            <h3>Drive</h3>
            <button type="button" className={`row ${simulating ? 'active' : ''}`} onClick={startSim}>
              {simulating ? 'Stop demo drive' : 'Start demo drive'}
            </button>
            <button
              type="button"
              className={`row ${vigilanceOn ? 'active' : ''}`}
              onClick={() => setVigilanceOn((v) => !v)}
            >
              {vigilanceOn ? 'Vigilance on' : 'Enable edge vigilance'}
            </button>
            <button
              type="button"
              className={`row ${simFatigue ? 'active' : ''}`}
              onClick={() => setSimFatigue((s) => !s)}
            >
              Simulate fatigue
            </button>

            <h3>Map</h3>
            <button
              type="button"
              className={`row ${mapMode === 'satellite' ? 'active' : ''}`}
              onClick={() => setMapMode('satellite')}
            >
              Satellite hybrid (Google)
            </button>
            <button
              type="button"
              className={`row ${mapMode === 'satellite-pure' ? 'active' : ''}`}
              onClick={() => setMapMode('satellite-pure')}
            >
              Satellite only
            </button>
            <button
              type="button"
              className={`row ${mapMode === 'streets' ? 'active' : ''}`}
              onClick={() => setMapMode('streets')}
            >
              Bright streets
            </button>
            <button type="button" className="row" onClick={cacheOffline}>
              Cache offline corridor
            </button>

            <h3>Emergency</h3>
            <button type="button" className="row" onClick={openSos}>
              SOS roadside dispatch
            </button>
          </div>
        </div>
      )}

      <NavigationModal
        open={navOpen}
        onClose={() => setNavOpen(false)}
        nodes={roadNodes}
        algorithms={algorithms}
        srcNode={srcNode}
        dstNode={dstNode}
        srcLabel={srcCustomLabel || originObj?.name || srcNode}
        dstLabel={dstCustomLabel || destObj?.name || dstNode}
        onSelectOrigin={(opt) => {
          setUseGpsAsOrigin(false)
          setSrcNode(opt.node_id)
          setSrcCustomLabel(opt.name)
        }}
        onSelectDestination={(opt) => {
          setDstNode(opt.node_id)
          setDstCustomLabel(opt.name)
        }}
        onSwapEndpoints={() => {
          setUseGpsAsOrigin(false)
          const oldSrc = srcNode
          const oldSrcLbl = srcCustomLabel || originObj?.name || srcNode
          const oldDst = dstNode
          const oldDstLbl = dstCustomLabel || destObj?.name || dstNode
          setSrcNode(oldDst)
          setSrcCustomLabel(oldDstLbl)
          setDstNode(oldSrc)
          setDstCustomLabel(oldSrcLbl)
        }}
        onUseMyGpsOrigin={useMyLiveGpsOrigin}
        onStartMapPick={(mode) => {
          setMapPickMode(mode)
          setNavOpen(false)
          showToast(
            mode === 'src' ? 'Tap anywhere on the map to set Origin (A)' : 'Tap anywhere on the map to set Destination (B)',
            'ok',
          )
        }}
        gpsStatus={gps.status}
        gpsAccuracyM={gps.accuracyM}
        liveGpsEnabled={liveGpsEnabled}
        onToggleLiveGps={() => setLiveGpsEnabled((v) => !v)}
        onRetryNetwork={loadRoutingNetwork}
        multiMethod={multiMethod}
        onChangeMultiMethod={setMultiMethod}
        departureHour={departureHour}
        onChangeDepartureHour={setDepartureHour}
        rainMm={rainMm}
        onChangeRainMm={setRainMm}
        allPaths={allPaths}
        selectedRouteIdx={selectedRouteIdx}
        onSelectRoute={(idx) => {
          setSingleResult(null)
          setSelectedRouteIdx(idx)
          setNavOpen(false)
        }}
        activeAlgorithm={activeAlgorithm}
        weightMode={weightMode}
        onChangeWeightMode={setWeightMode}
        onRunSingleAlgorithm={runSingleAlgorithm}
        singleResult={singleResult}
        onRunBenchmark={runBenchmark}
        benchmark={benchmark}
        onRunHmmDemo={runHmmDemo}
        hmmMatch={hmmMatch}
        tunnelClosed={tunnelClosed}
        onToggleTunnelClosure={toggleTunnelClosure}
        loading={navLoading}
      />

      {sosOpen && (
        <div className="overlay" onClick={() => setSosOpen(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h2>SOS roadside dispatch</h2>
            <p className="sub">Verified vendors within 15 km · transparent pricing</p>

            <div className="field">
              <label>Vehicle model</label>
              <input
                value={sosForm.vehicle_model}
                onChange={(e) => setSosForm({ ...sosForm, vehicle_model: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Service</label>
              <select
                value={sosForm.service_domain}
                onChange={(e) =>
                  setSosForm({
                    ...sosForm,
                    service_domain: e.target.value,
                    diagnostic_code: e.target.value,
                  })
                }
              >
                <option value="PUNCTURE">Puncture</option>
                <option value="MECHANIC">Mechanic</option>
                <option value="CRANE">Crane / recovery</option>
                <option value="CLINIC">Medical clinic</option>
              </select>
            </div>

            {sosPreview[0] && (
              <div className="pricing">
                Nearest: <strong>{sosPreview[0].business_name}</strong>
                <br />
                {fmtDist(sosPreview[0].distance_m)} · Total{' '}
                <strong>₹{Number(sosPreview[0].total_fee ?? 0).toFixed(0)}</strong>
              </div>
            )}

            <div className="modal-actions">
              <button type="button" onClick={() => setSosOpen(false)}>
                Cancel
              </button>
              <button type="button" className="confirm" onClick={submitSos}>
                Dispatch SOS
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
