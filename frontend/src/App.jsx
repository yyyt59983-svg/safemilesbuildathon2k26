import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, loadCorridorCache, saveCorridorCache } from './api'
import NavigationModal from './components/NavigationModal'
import SafeMap from './components/SafeMap'
import { useRealtimeGps } from './hooks/useRealtimeGps'
import { useVigilance } from './hooks/useVigilance'
import { createSimulator } from './simulation'
import { playDrowsySiren, speak, startContinuousSiren, stopContinuousSiren, stopSpeech, unlockAudio } from './voice'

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

const MAP_CATEGORIES = [
  { id: 'restaurant', label: 'Restaurants', emoji: '🍽️' },
  { id: 'shop', label: 'Shops', emoji: '🛍️' },
  { id: 'pharmacy', label: 'Pharmacies', emoji: '💊' },
  { id: 'hospital', label: 'Hospitals', emoji: '🏥' },
  { id: 'fuel', label: 'Fuel', emoji: '⛽' },
  { id: 'atm', label: 'ATMs', emoji: '🏦' },
  { id: 'car_repair', label: 'Mechanics', emoji: '🔧' },
]

function fmtDist(m) {
  if (m == null) return '—'
  if (m < 1000) return `${Math.round(m)} m`
  return `${(m / 1000).toFixed(1)} km`
}

function distMeters(lat1, lon1, lat2, lon2) {
  const toRad = (d) => (d * Math.PI) / 180
  const r = 6371000
  const dLat = toRad(lat2 - lat1)
  const dLon = toRad(lon2 - lon1)
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2
  return r * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

function placeIconFor(cat = '') {
  const c = String(cat).toLowerCase()
  if (c.includes('restaurant') || c.includes('fast_food') || c.includes('dhaba') || c.includes('food')) return '🍽️'
  if (c.includes('cafe') || c.includes('coffee') || c.includes('bakery')) return '☕'
  if (c.includes('hospital') || c.includes('clinic') || c.includes('pharmacy') || c.includes('doctor')) return '🏥'
  if (c.includes('puncture') || c.includes('tyre')) return '🛞'
  if (c.includes('mechanic') || c.includes('car_repair') || c.includes('auto')) return '🔧'
  if (c.includes('crane')) return '🏗️'
  if (c.includes('fuel') || c.includes('gas') || c.includes('petrol')) return '⛽'
  if (c.includes('temple') || c.includes('worship') || c.includes('hindu') || c.includes('church') || c.includes('mosque')) return '🛕'
  if (c.includes('hotel') || c.includes('rest') || c.includes('lodge') || c.includes('guest')) return '🛏️'
  if (c.includes('park') || c.includes('truck')) return '🅿️'
  if (c.includes('school') || c.includes('college') || c.includes('university')) return '🏫'
  if (c.includes('shop') || c.includes('supermarket') || c.includes('mall') || c.includes('store') || c.includes('company')) return '🏪'
  return '📍'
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
  const [osmPlaces, setOsmPlaces] = useState([])
  const [activePlaceCategory, setActivePlaceCategory] = useState(null)
  const [online, setOnline] = useState(true)
  const [simulating, setSimulating] = useState(false)
  const [vigilanceOn, setVigilanceOn] = useState(false)
  const [simFatigue, setSimFatigue] = useState(false)
  const [selectedHazard, setSelectedHazard] = useState(null)
  const [hazardPopupVisible, setHazardPopupVisible] = useState(false)
  const [weatherPopupVisible, setWeatherPopupVisible] = useState(false)
  const [aiRisk, setAiRisk] = useState(null)
  const [riskPopupVisible, setRiskPopupVisible] = useState(false)
  const [sheetExpanded, setSheetExpanded] = useState(false)
  const [sheetDragY, setSheetDragY] = useState(0)
  const [toast, setToast] = useState(null)
  const hazardTimerRef = useRef(null)
  const weatherTimerRef = useRef(null)
  const riskTimerRef = useRef(null)
  const lastRiskKeyRef = useRef('')
  const lastPopupHazardKeyRef = useRef('')
  const sheetDragStartRef = useRef(null)
  const sheetScrollRef = useRef(null)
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
  const [srcCoord, setSrcCoord] = useState(null)
  const [dstCoord, setDstCoord] = useState(null)
  const [srcCustomLabel, setSrcCustomLabel] = useState('')
  const [dstCustomLabel, setDstCustomLabel] = useState('')
  const [selectedPlace, setSelectedPlace] = useState(null)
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
          setSrcCoord((prev) => {
            if (
              prev &&
              Math.abs(prev.lat - pos.latitude) < 0.0014 &&
              Math.abs(prev.lon - pos.longitude) < 0.0014
            ) {
              return prev
            }
            return { lat: pos.latitude, lon: pos.longitude, name: `My GPS (${pos.snapped.road_name})` }
          })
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
        const effRain = Math.max(rainMm, weather?.precipitation_mm_hr || 0)
        const weatherCat = effRain >= 15 ? 'Heavy Rain' : effRain >= 1 ? 'Rain' : 'Clear'
        const visM = effRain >= 15 ? 220 : effRain >= 1 ? 550 : 850
        const hrNow = new Date().getHours()
        const isNight = hrNow < 6 || hrNow >= 19 ? 1 : 0

        const [h, m, p, tr, allH, allM, riskRes] = await Promise.all([
          api.hazardsNearby(body),
          api.merchantsNearby(body, false),
          api.poisNearby(body),
          api.triggerRadius(pos.speedMps || 0),
          api.hazards(),
          api.merchants(),
          api
            .riskPredict({
              lat: pos.latitude,
              lon: pos.longitude,
              speed_kmh: pos.speedKmh || 45,
              weather: weatherCat,
              visibility_m: visM,
              is_night: isNight,
              curvature_deg: 5.0,
            })
            .catch(() => null),
        ])
        const hMap = Object.fromEntries(h.map((x) => [x.id, x]))
        const mMap = Object.fromEntries(m.map((x) => [x.id, x]))
        setHazards(allH.map((x) => (hMap[x.id] ? hMap[x.id] : { ...x, approaching: false })))
        setMerchants(allM.map((x) => (mMap[x.id] ? mMap[x.id] : { ...x })))
        setPois(p)
        setTriggerR(tr.trigger_radius_m)
        if (riskRes) {
          setAiRisk(riskRes)
          const rk = `${riskRes.risk_tier}:${riskRes.matched_zone?.location_name || 'clear'}`
          if (riskRes.risk_tier === 'HIGH' && lastRiskKeyRef.current !== rk) {
            lastRiskKeyRef.current = rk
            setRiskPopupVisible(true)
            if (riskTimerRef.current) clearTimeout(riskTimerRef.current)
            riskTimerRef.current = setTimeout(() => setRiskPopupVisible(false), 5000)
          }
        }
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
    async (
      src = srcNode,
      dst = dstNode,
      method = multiMethod,
      hr = departureHour,
      rain = rainMm,
      closed = closedEdges,
      sCoord = srcCoord,
      dCoord = dstCoord,
    ) => {
      const effSrcCoord =
        sCoord ||
        (useGpsAsOrigin
          ? { lat: vehicleRef.current.latitude, lon: vehicleRef.current.longitude }
          : null)
      if (!src && !effSrcCoord) {
        setAllPaths([])
        setSingleResult(null)
        return []
      }
      if (!dst && !dCoord) {
        setAllPaths([])
        setSingleResult(null)
        return []
      }
      setNavLoading(true)
      try {
        const res = await api.routingAllPaths({
          src: src || undefined,
          dst: dst || undefined,
          src_lat: effSrcCoord?.lat ?? undefined,
          src_lon: effSrcCoord?.lon ?? undefined,
          dst_lat: dCoord?.lat ?? undefined,
          dst_lon: dCoord?.lon ?? undefined,
          method,
          max_paths: 15,
          max_stretch: 1.9,
          departure_hour: hr,
          rain_mm_hr: rain,
          use_gnn: true,
          closed_edges: closed,
        })
        const paths = res.paths || []
        setAllPaths(paths)
        setSelectedRouteIdx(0)
        setSingleResult(null)
        return paths
      } catch (e) {
        showToast(e.message || 'Routing failed', 'danger')
        return []
      } finally {
        setNavLoading(false)
      }
    },
    [srcNode, dstNode, srcCoord, dstCoord, multiMethod, departureHour, rainMm, closedEdges, showToast],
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
      ; (async () => {
        try {
          const [allH, allM, allP, nearby] = await Promise.all([
            api.hazards(),
            api.merchants(),
            api.pois().catch(() => []),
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
          if (allP?.length) setPois(allP)
          await refreshSpatial(vehicle)
          api.weather(vehicle.latitude, vehicle.longitude).then(setWeather).catch(() => { })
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
    if (now - lastVigilanceSpeak.current >= 3800) {
      lastVigilanceSpeak.current = now
      speak(vigilance.message, vigilance.level >= 2 ? 'critical' : 'hazard')
      showToast(vigilance.message, vigilance.level >= 2 ? 'danger' : 'warn')
    }
    if (vigilance.level === 1) {
      playDrowsySiren(1)
    }
  }, [vigilance.level, vigilance.message, vigilanceOn, showToast])

  useEffect(() => {
    if (vigilanceOn && vigilance.level >= 2) {
      startContinuousSiren(vigilance.level)
    } else {
      stopContinuousSiren()
    }
  }, [vigilanceOn, vigilance.level])

  useEffect(() => () => stopContinuousSiren(), [])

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
    if ((!srcNode && !srcCoord) || (!dstNode && !dstCoord)) {
      showToast('Select Origin (A) and Destination (B) first', 'warn')
      return
    }
    setNavLoading(true)
    try {
      const res = await api.routingSolve({
        src: srcNode || undefined,
        dst: dstNode || undefined,
        src_lat: srcCoord?.lat ?? undefined,
        src_lon: srcCoord?.lon ?? undefined,
        dst_lat: dstCoord?.lat ?? undefined,
        dst_lon: dstCoord?.lon ?? undefined,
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
      if (mapPickMode === 'src') {
        const snapped = await api.routingSnap(lat, lon)
        const pickedId = snapped.node_id
        setUseGpsAsOrigin(false)
        setSrcNode(pickedId)
        setSrcCoord({ lat, lon })
        setSrcCustomLabel(`${snapped.node_name} (${snapped.road_name})`)
        setMapPickMode(null)
        setNavOpen(true)
        showToast(`Origin snapped to ${snapped.road_name} (${snapped.offset_m}m)`, 'ok')
        return
      }
      if (mapPickMode === 'dst') {
        const snapped = await api.routingSnap(lat, lon)
        const pickedId = snapped.node_id
        if (!srcNode && !srcCoord) {
          const originSnap = gps.snappedInfo?.node_id
            ? { node_id: gps.snappedInfo.node_id, road_name: gps.snappedInfo.road_name }
            : await api.routingSnap(vehicle.latitude, vehicle.longitude)
          if (originSnap?.node_id) {
            setSrcNode(originSnap.node_id)
            setSrcCoord({ lat: vehicle.latitude, lon: vehicle.longitude })
            setSrcCustomLabel(`My GPS (${originSnap.road_name})`)
          }
        }
        setDstNode(pickedId)
        setDstCoord({ lat, lon })
        setDstCustomLabel(`${snapped.node_name} (${snapped.road_name})`)
        setMapPickMode(null)
        setNavOpen(true)
        showToast(`Destination set to ${snapped.road_name}`, 'ok')
        return
      }

      // Normal map tap: inspect stop / shop / restaurant details like Google Maps (without dropping a pin)
      setSelectedPlace({
        kind: 'loading',
        id: `${lat.toFixed(5)},${lon.toFixed(5)}`,
        name: 'Checking stop details…',
        category: 'place',
        category_label: 'Looking up nearby place',
        subtitle: 'Fetching name, hours & address',
        lat,
        lon,
      })
      const rev = await api.routingReverse(lat, lon)
      const plLat = rev.lat ?? lat
      const plLon = rev.lon ?? lon
      setSelectedPlace({
        kind: rev.kind || 'place',
        id: rev.id || `${plLat.toFixed(5)},${plLon.toFixed(5)}`,
        name: rev.name || rev.road_name || 'Roadside Stop',
        category: rev.category || 'place',
        category_label: rev.category_label || 'Stop',
        address: rev.address || rev.subtitle || rev.road_name,
        subtitle: rev.subtitle || rev.road_name,
        phone: rev.phone,
        opening_hours: rev.opening_hours,
        website: rev.website,
        description: rev.description,
        rating: rev.rating,
        fee: rev.fee,
        is_24_7: rev.is_24_7,
        distance_m: distMeters(vehicle.latitude, vehicle.longitude, plLat, plLon),
        node_id: rev.node_id,
        lat: plLat,
        lon: plLon,
      })
    } catch {
      /* ignore */
    }
  }

  const useMyLiveGpsOrigin = () => {
    setLiveGpsEnabled(true)
    setUseGpsAsOrigin(true)
    gps.requestOnce()
    setSrcCoord({ lat: vehicle.latitude, lon: vehicle.longitude })
    if (gps.snappedInfo?.node_id) {
      setSrcNode(gps.snappedInfo.node_id)
      setSrcCustomLabel(`My GPS (${gps.snappedInfo.road_name})`)
      showToast(`Origin set to live GPS on ${gps.snappedInfo.road_name}`, 'ok')
    } else {
      setSrcCustomLabel('My Location (GPS)')
      showToast('Origin set to current location', 'ok')
    }
  }

  const startSim = (overrideCoords = null) => {
    const useCoords = Array.isArray(overrideCoords) && overrideCoords.length >= 2 ? overrideCoords : activeRouteCoords
    if (simRef.current?.running && !overrideCoords) {
      simRef.current.stop()
      simRef.current = null
      setSimulating(false)
      setVehicle((v) => ({ ...v, speedMps: 0, speedKmh: 0 }))
      return
    }
    if (simRef.current?.running) {
      simRef.current.stop()
      simRef.current = null
    }
    if (useCoords.length < 2) {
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
      routeCoords: useCoords,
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

  const ensureRouteForViewOrStart = async (routeObj, targetPlace = null) => {
    if (!targetPlace && routeObj?.geometry?.length >= 2) return routeObj
    if (!targetPlace && activeRoute?.geometry?.length >= 2) return activeRoute

    const origCoord = useGpsAsOrigin
      ? { lat: vehicle.latitude, lon: vehicle.longitude }
      : (srcCoord || (originObj ? { lat: originObj.lat, lon: originObj.lon } : { lat: vehicle.latitude, lon: vehicle.longitude }))
    const destPt = targetPlace
      ? { lat: targetPlace.lat, lon: targetPlace.lon }
      : (dstCoord || (destObj ? { lat: destObj.lat, lon: destObj.lon } : null))

    if (!destPt) return null

    const srcId = srcNode || undefined
    const dstId = targetPlace?.node_id || dstNode || undefined
    if (targetPlace) {
      if (!srcNode && !srcCoord) {
        setSrcCoord(origCoord)
        setSrcCustomLabel('My Location')
      }
      if (targetPlace.node_id) setDstNode(targetPlace.node_id)
      setDstCoord({ lat: targetPlace.lat, lon: targetPlace.lon })
      setDstCustomLabel(targetPlace.name)
    }

    const paths = await loadAllPaths(
      srcId,
      dstId,
      multiMethod,
      departureHour,
      rainMm,
      closedEdges,
      origCoord,
      destPt,
    )
    return paths?.[0] || null
  }

  const viewDirectionsOnMap = async (routeObj, targetPlace = null) => {
    const resolved = await ensureRouteForViewOrStart(routeObj, targetPlace)
    const coords = resolved?.geometry
    if (!coords || coords.length < 2) {
      showToast('Select two different Origin & Destination points to view directions', 'warn')
      return
    }
    const lons = coords.map((c) => c[0])
    const lats = coords.map((c) => c[1])
    const minLon = Math.min(...lons)
    const maxLon = Math.max(...lons)
    const minLat = Math.min(...lats)
    const maxLat = Math.max(...lats)
    const span = Math.max(maxLon - minLon, maxLat - minLat, 0.015)
    const zoom = Math.max(5.8, Math.min(15.2, Math.log2(360 / span) - 1.1))
    followRef.current = false
    setViewState((vs) => ({
      ...vs,
      longitude: (minLon + maxLon) / 2,
      latitude: (minLat + maxLat) / 2,
      zoom,
    }))
    setNavOpen(false)
    setSelectedPlace(null)
    const distKm = ((resolved.distance_m ?? 0) / 1000).toFixed(1)
    const mins = Math.max(1, Math.round((resolved.duration_s ?? 0) / 60))
    showToast(`Directions ready: ${distKm} km · ${mins} min`, 'ok')
  }

  const startJourneyFromPanel = async (routeObj, targetPlace = null) => {
    if (simRef.current?.running && !targetPlace) {
      startSim()
      setNavOpen(false)
      return
    }
    const resolved = await ensureRouteForViewOrStart(routeObj, targetPlace)
    const coords = resolved?.geometry
    if (!coords || coords.length < 2) {
      showToast('Select two different Origin & Destination points to start journey', 'warn')
      return
    }
    setNavOpen(false)
    setSelectedPlace(null)
    startSim(coords)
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
  const topHazardKey = topHazard ? `${topHazard.id}:${topHazard.approaching ? '1' : '0'}` : ''

  useEffect(() => {
    if (!topHazardKey) {
      setHazardPopupVisible(false)
      return
    }
    if (lastPopupHazardKeyRef.current === topHazardKey) return
    lastPopupHazardKeyRef.current = topHazardKey
    setHazardPopupVisible(true)
    if (hazardTimerRef.current) clearTimeout(hazardTimerRef.current)
    hazardTimerRef.current = setTimeout(() => {
      setHazardPopupVisible(false)
    }, 5000)
  }, [topHazardKey])

  useEffect(() => {
    if (!weather) return
    setWeatherPopupVisible(true)
    if (weatherTimerRef.current) clearTimeout(weatherTimerRef.current)
    weatherTimerRef.current = setTimeout(() => {
      setWeatherPopupVisible(false)
    }, 5000)
  }, [weather])

  useEffect(() => {
    return () => {
      if (hazardTimerRef.current) clearTimeout(hazardTimerRef.current)
      if (weatherTimerRef.current) clearTimeout(weatherTimerRef.current)
      if (riskTimerRef.current) clearTimeout(riskTimerRef.current)
    }
  }, [])

  // Load real-world stores/restaurants/pharmacies on map when zoomed in or category pill selected
  useEffect(() => {
    const zoom = viewState?.zoom || 0
    if (!activePlaceCategory && zoom < 13.0) {
      setOsmPlaces([])
      return
    }
    const spanDeg = zoom >= 15 ? 0.008 : zoom >= 13.5 ? 0.015 : 0.024
    let alive = true
    const t = setTimeout(async () => {
      try {
        const res = await api.placesNearby(
          viewState.latitude,
          viewState.longitude,
          activePlaceCategory || 'all',
          spanDeg,
        )
        if (!alive) return
        setOsmPlaces(res.places || [])
      } catch {
        /* ignore offline */
      }
    }, 320)
    return () => {
      alive = false
      clearTimeout(t)
    }
  }, [viewState.latitude, viewState.longitude, viewState.zoom, activePlaceCategory])

  const onSheetPointerDown = (e) => {
    sheetDragStartRef.current = { y: e.clientY, moved: false }
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }

  const onSheetPointerMove = (e) => {
    if (!sheetDragStartRef.current) return
    const dy = e.clientY - sheetDragStartRef.current.y
    if (Math.abs(dy) > 4) sheetDragStartRef.current.moved = true
    setSheetDragY(Math.max(-90, Math.min(90, dy)))
  }

  const onSheetPointerUp = (e) => {
    if (!sheetDragStartRef.current) return
    const dy = e.clientY - sheetDragStartRef.current.y
    const { moved } = sheetDragStartRef.current
    sheetDragStartRef.current = null
    setSheetDragY(0)
    if (!moved || Math.abs(dy) < 8) {
      setSheetExpanded((v) => !v)
    } else if (dy < -24) {
      setSheetExpanded(true)
    } else if (dy > 24) {
      setSheetExpanded(false)
    }
  }

  const filteredMerchants = useMemo(() => {
    if (shopFilter === 'NEARBY') return merchants
    return merchants.filter((m) => m.service_domain === shopFilter)
  }, [merchants, shopFilter])

  const clinicCount = merchants.filter((m) => m.service_domain === 'CLINIC').length
  const drowsy = vigilanceOn && vigilance.level >= 1
  const originObj = useMemo(() => roadNodes.find((n) => n.id === srcNode) || null, [roadNodes, srcNode])
  const destObj = useMemo(() => roadNodes.find((n) => n.id === dstNode) || null, [roadNodes, dstNode])
  const originPin = srcCoord || originObj
  const destPin = dstCoord || destObj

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
          <div className={`vigilance-pane ${vigilance.level >= 2 ? 'alert-crit' : vigilance.level === 1 ? 'alert-warn' : ''}`}>
            <video ref={vigilance.videoRef} muted playsInline />
            <canvas ref={vigilance.canvasRef} />
            <div className="vig-top-bar">
              <span
                className={`vig-status ${vigilance.eyesClosed
                  ? 'closed'
                  : vigilance.faceDetected
                    ? 'open'
                    : 'search'
                  }`}
              >
                {vigilance.eyesClosed
                  ? `😴 EYES CLOSED ${(vigilance.closedMs / 1000).toFixed(1)}s`
                  : vigilance.faceDetected
                    ? '👁️ EYES OPEN'
                    : vigilance.engineStatus === 'loading'
                      ? '⏳ LOADING AI'
                      : '👤 ALIGN FACE'}
              </span>
              <div className="vig-top-actions">
                <button
                  type="button"
                  className={`vig-mini-btn ${simFatigue ? 'active' : ''}`}
                  onClick={() => {
                    unlockAudio()
                    setSimFatigue((s) => !s)
                  }}
                >
                  {simFatigue ? 'Stop Test' : 'Test Alert'}
                </button>
                <button
                  type="button"
                  className="vig-mini-btn close"
                  aria-label="Close Proxi camera"
                  onClick={() => {
                    setVigilanceOn(false)
                    setSimFatigue(false)
                    if (tab === 'proxi') setTab('home')
                  }}
                >
                  ✕
                </button>
              </div>
            </div>
            <div className="vigilance-hud">
              <div className={`vig-chip ${vigilance.level >= 2 ? 'danger' : vigilance.level === 1 ? 'warn' : ''}`}>
                EAR <strong>{vigilance.ear.toFixed(2)}</strong>
              </div>
              <div className={`vig-chip ${vigilance.weaving > 5 ? 'warn' : ''}`}>
                Weave <strong>{vigilance.weaving.toFixed(1)}</strong>
              </div>
              <div className={`vig-chip ${vigilance.level >= 2 ? 'danger' : vigilance.level === 1 ? 'warn' : ''}`}>
                L<strong>{vigilance.level}</strong>
              </div>
              <div className="vig-chip">
                {vigilance.engineStatus === 'mediapipe' ? 'AI Mesh' : vigilance.engineStatus === 'loading' ? 'Loading…' : 'Sim/Cam'}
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
              osmPlaces={osmPlaces}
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
              originNode={originPin}
              destNode={destPin}
              selectedPlace={selectedPlace}
              onSelectPlace={(pl) => {
                setSelectedPlace(pl)
                followRef.current = false
                setViewState((vs) => ({
                  ...vs,
                  longitude: pl.lon,
                  latitude: pl.lat,
                  zoom: Math.max(vs.zoom, 13.5),
                }))
              }}
              hmmMatch={hmmMatch}
              onMapClick={handleMapClick}
              mapMode={mapMode}
            />
          </div>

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

          <div className="map-cat-strip">
            {MAP_CATEGORIES.map((cat) => {
              const active = activePlaceCategory === cat.id
              return (
                <button
                  key={cat.id}
                  type="button"
                  className={`map-cat-chip ${active ? 'active' : ''}`}
                  onClick={() => {
                    const next = active ? null : cat.id
                    setActivePlaceCategory(next)
                    if (next && (viewState.zoom || 0) < 13.6) {
                      followRef.current = false
                      setViewState((vs) => ({ ...vs, zoom: 14.0 }))
                    }
                  }}
                >
                  <span>{cat.emoji}</span>
                  <span>{cat.label}</span>
                </button>
              )
            })}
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
            {riskPopupVisible && aiRisk && (
              <button
                type="button"
                className="alert-banner caution critical"
                onClick={() => setRiskPopupVisible(false)}
              >
                <div className="ico">
                  <IconWarn />
                </div>
                <div className="body">
                  <strong>
                    AI Risk {Math.round(aiRisk.risk_score * 100)}% ({aiRisk.risk_tier})
                  </strong>
                  <span>{aiRisk.alert_message}</span>
                </div>
                <span className="chev">›</span>
              </button>
            )}
            {hazardPopupVisible && topHazard && (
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
                  setHazardPopupVisible(false)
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
            {weatherPopupVisible && weather && (
              <button
                type="button"
                className="alert-banner weather"
                onClick={() => setWeatherPopupVisible(false)}
              >
                <div className="ico">
                  <IconRain />
                </div>
                <div className="body">
                  <strong>
                    {weather.is_hazard
                      ? 'High Rainfall Detected — Reduce Speed'
                      : 'Corridor weather monitored'}
                  </strong>
                  <span>
                    {`${weather.precipitation_mm_hr.toFixed(1)} mm/hr · Open-Meteo`}
                  </span>
                </div>
                <span className="chev">›</span>
              </button>
            )}
          </div>

          <div className="map-fabs">
            <button
              type="button"
              className={`fab ${vigilanceOn ? 'active' : ''}`}
              title="Proxi eye-closure vigilance"
              onClick={() => {
                unlockAudio()
                setVigilanceOn((v) => !v)
              }}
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

          <div className="zone-legend" title="Hazard zone colors">
            <span className="zl-item"><i className="zl-dot red" />Accident</span>
            <span className="zl-item"><i className="zl-dot yellow" />Ghat</span>
            <span className="zl-item"><i className="zl-dot orange" />Landslide</span>
            <span className="zl-item"><i className="zl-dot gray" />Theft</span>
          </div>

          <div className="attrib-mini">Map data © Google · SafeMiles</div>

          {selectedPlace && (
            <div className="place-card">
              <div className="place-card-top">
                <div className="place-card-ico">{placeIconFor(selectedPlace.category)}</div>
                <div className="place-card-title">
                  <strong>{selectedPlace.name}</strong>
                  <div className="place-card-meta">
                    {selectedPlace.category_label && (
                      <span className="place-badge">{selectedPlace.category_label}</span>
                    )}
                    {selectedPlace.rating != null && (
                      <span className="place-rating">★ {Number(selectedPlace.rating).toFixed(1)}</span>
                    )}
                    {selectedPlace.distance_m != null && (
                      <span className="place-dist">{fmtDist(selectedPlace.distance_m)} away</span>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  className="close-x"
                  aria-label="Close stop details"
                  onClick={() => setSelectedPlace(null)}
                >
                  ✕
                </button>
              </div>

              <div className="place-details-body">
                {(selectedPlace.address || selectedPlace.subtitle) && (
                  <div className="place-detail-row">
                    <span>📍</span>
                    <span>{selectedPlace.address || selectedPlace.subtitle}</span>
                  </div>
                )}
                {selectedPlace.opening_hours && (
                  <div className="place-detail-row">
                    <span>🕒</span>
                    <span className={selectedPlace.is_24_7 ? 'ok-txt' : ''}>{selectedPlace.opening_hours}</span>
                  </div>
                )}
                {selectedPlace.phone && (
                  <div className="place-detail-row">
                    <span>📞</span>
                    <a href={`tel:${selectedPlace.phone}`}>{selectedPlace.phone}</a>
                  </div>
                )}
                {selectedPlace.description && (
                  <div className="place-detail-row">
                    <span>ℹ️</span>
                    <span>{selectedPlace.description}</span>
                  </div>
                )}
                {selectedPlace.website && (
                  <div className="place-detail-row">
                    <span>🌐</span>
                    <a
                      href={selectedPlace.website.startsWith('http') ? selectedPlace.website : `https://${selectedPlace.website}`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {selectedPlace.website}
                    </a>
                  </div>
                )}
              </div>

              <div className="place-card-actions">
                <button
                  type="button"
                  className="nav-btn-dir"
                  onClick={() => viewDirectionsOnMap(null, selectedPlace)}
                >
                  🧭 Directions
                </button>
                <button
                  type="button"
                  className="nav-btn-start"
                  onClick={() => startJourneyFromPanel(null, selectedPlace)}
                >
                  ▶ Start
                </button>
                {selectedPlace.kind === 'merchant' && (
                  <button
                    type="button"
                    className="place-btn-sos"
                    onClick={() => {
                      const d = selectedPlace.data
                      setSosForm((f) => ({
                        ...f,
                        service_domain: d.service_domain,
                        diagnostic_code: d.service_domain,
                      }))
                      setSosPreview([d])
                      setSosOpen(true)
                      setSelectedPlace(null)
                    }}
                  >
                    SOS
                  </button>
                )}
              </div>
            </div>
          )}

          {drowsy && (
            <div className={`drowsy-overlay ${vigilance.level === 1 ? 'warn-only' : ''}`}>
              <h2>
                {vigilance.level >= 2 ? '🔊 EYES CLOSED · SIREN ACTIVE' : 'WARNING · EYES CLOSING'}
                <em>{vigilance.level >= 2 ? 'CONTINUOUS ALARM · PULL OVER & REST' : 'STAY ALERT · FOCUS ON ROAD'}</em>
                <button
                  type="button"
                  className="drowsy-ack-btn"
                  onClick={() => {
                    stopContinuousSiren()
                    stopSpeech()
                    setSimFatigue(false)
                    vigilance.resetFatigue()
                  }}
                >
                  I&apos;m Awake
                </button>
              </h2>
            </div>
          )}
        </div>
      </div>

      <section
        className={`sheet ${sheetExpanded ? 'open' : ''}`}
        style={sheetDragY ? { transform: `translateY(${Math.max(-36, Math.min(36, sheetDragY * 0.4))}px)` } : undefined}
      >
        <div
          className="sheet-handle"
          role="button"
          tabIndex={0}
          aria-expanded={sheetExpanded}
          aria-label="Slide or scroll telemetry and nearby shops"
          onPointerDown={onSheetPointerDown}
          onPointerMove={onSheetPointerMove}
          onPointerUp={onSheetPointerUp}
          onPointerCancel={onSheetPointerUp}
          onWheel={(e) => {
            if (!sheetExpanded && Math.abs(e.deltaY) > 6) {
              setSheetExpanded(true)
            } else if (sheetExpanded && e.deltaY < -20) {
              setSheetExpanded(false)
            }
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') setSheetExpanded((v) => !v)
          }}
        >
          <span className="sheet-grab" />
          <div className="sheet-peek">
            <span>
              {Math.round(vehicle.speedKmh)} km/h · R {Math.round(displayTriggerR)}m
              {aiRisk ? ` · AI ${Math.round(aiRisk.risk_score * 100)}% ${aiRisk.risk_tier}` : ''}
            </span>
            <em>{sheetExpanded ? 'Slide down ▾' : 'Slide up · Nearby shops ▴'}</em>
          </div>
        </div>

        <div
          ref={sheetScrollRef}
          className="sheet-body"
          onWheel={(e) => {
            if (sheetExpanded && sheetScrollRef.current?.scrollTop === 0 && e.deltaY < -35) {
              setSheetExpanded(false)
            }
          }}
        >
          <div className="speed-strip">
            <div className="pill">
              <div className="lbl">Speed</div>
              <div className="val amber">{Math.round(vehicle.speedKmh)}</div>
            </div>
            <div className="pill">
              <div className="lbl">Trigger R</div>
              <div className="val blue">{Math.round(displayTriggerR)}m</div>
            </div>
            <div className="pill" title={aiRisk?.alert_message || 'Random Forest + Proximity AI Road Risk'}>
              <div className="lbl">AI Risk</div>
              <div
                className={`val ${aiRisk?.risk_tier === 'HIGH'
                  ? 'danger'
                  : aiRisk?.risk_tier === 'MODERATE'
                    ? 'amber'
                    : 'green'
                  }`}
              >
                {aiRisk ? `${Math.round(aiRisk.risk_score * 100)}%` : 'LOW'}
              </div>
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

          {filteredMerchants.length > 0 && (
            <div className="sheet-merchant-list">
              {filteredMerchants.slice(0, 8).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  className="sheet-merchant-row"
                  onClick={() => {
                    setSelectedPlace({
                      kind: 'merchant',
                      id: m.id,
                      name: m.business_name,
                      category: m.service_domain.toLowerCase(),
                      category_label: m.service_domain.replace('_', ' '),
                      address: `Standard callout fee ₹${Math.round(m.callout_fee_standard || 0)}`,
                      subtitle: `${m.service_domain}${m.distance_m != null ? ` · ${fmtDist(m.distance_m)}` : ''}`,
                      phone: m.phone_verified,
                      opening_hours: m.is_24_7 ? 'Open 24 hours' : 'Standard hours',
                      description: `Verified roadside partner · ★ ${(m.rating || 4.6).toFixed(1)}`,
                      rating: m.rating,
                      fee: m.callout_fee_standard,
                      is_24_7: m.is_24_7,
                      distance_m: m.distance_m ?? distMeters(vehicle.latitude, vehicle.longitude, m.latitude, m.longitude),
                      lat: m.latitude,
                      lon: m.longitude,
                      data: m,
                    })
                    setSheetExpanded(false)
                    followRef.current = false
                    setViewState((vs) => ({
                      ...vs,
                      longitude: m.longitude,
                      latitude: m.latitude,
                      zoom: 14.5,
                    }))
                  }}
                >
                  <div>
                    <strong>{m.business_name}</strong>
                    <span>
                      {m.service_domain}
                      {m.distance_m != null ? ` · ${fmtDist(m.distance_m)}` : ''}
                    </span>
                  </div>
                  <em>₹{Math.round(m.callout_fee_standard || 0)}</em>
                </button>
              ))}
            </div>
          )}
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
          className={`nav-item ${tab === 'proxi' || vigilanceOn ? 'active' : ''}`}
          onClick={() => {
            unlockAudio()
            if (vigilanceOn && tab === 'proxi') {
              setVigilanceOn(false)
              setSimFatigue(false)
              setTab('home')
            } else {
              setTab('proxi')
              setVigilanceOn(true)
            }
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
          if (opt.lat != null && opt.lon != null) {
            setSrcCoord({ lat: opt.lat, lon: opt.lon })
          }
          setSrcCustomLabel(opt.name)
        }}
        onSelectDestination={(opt) => {
          setDstNode(opt.node_id)
          if (opt.lat != null && opt.lon != null) {
            setDstCoord({ lat: opt.lat, lon: opt.lon })
          }
          setDstCustomLabel(opt.name)
        }}
        onSwapEndpoints={() => {
          setUseGpsAsOrigin(false)
          const oldSrc = srcNode
          const oldSrcCoord = srcCoord
          const oldSrcLbl = srcCustomLabel || originObj?.name || srcNode
          const oldDst = dstNode
          const oldDstCoord = dstCoord
          const oldDstLbl = dstCustomLabel || destObj?.name || dstNode
          setSrcNode(oldDst)
          setSrcCoord(oldDstCoord)
          setSrcCustomLabel(oldDstLbl)
          setDstNode(oldSrc)
          setDstCoord(oldSrcCoord)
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
        simulating={simulating}
        onViewDirections={viewDirectionsOnMap}
        onStartJourney={startJourneyFromPanel}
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
