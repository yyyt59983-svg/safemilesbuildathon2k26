const API = '/api/v1'

async function req(path, options = {}) {
  const res = await fetch(`${API}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    const detail = err.detail
    const msg = typeof detail === 'string' ? detail : JSON.stringify(detail) || 'Request failed'
    throw new Error(msg)
  }
  return res.json()
}

export const api = {
  health: () => req('/health'),
  hazards: () => req('/hazards'),
  merchants: () => req('/merchants'),
  pois: () => req('/pois'),
  hazardsNearby: (body) => req('/hazards/nearby', { method: 'POST', body: JSON.stringify(body) }),
  merchantsNearby: (body, emergency = true) =>
    req(`/merchants/nearby?emergency=${emergency}`, { method: 'POST', body: JSON.stringify(body) }),
  poisNearby: (body) => req('/pois/nearby', { method: 'POST', body: JSON.stringify(body) }),
  corridorCache: (body) => req('/corridor/cache', { method: 'POST', body: JSON.stringify(body) }),
  sos: (body) => req('/sos', { method: 'POST', body: JSON.stringify(body) }),
  weather: (lat, lon) => req(`/weather/hazard?latitude=${lat}&longitude=${lon}`),
  vigilance: (ear, weaving, gaze) =>
    req(`/vigilance/evaluate?ear=${ear}&weaving_index=${weaving}&gaze_sigma=${gaze}`, {
      method: 'POST',
    }),
  triggerRadius: (speedMps) => req(`/geo/trigger-radius?speed_mps=${speedMps}`),
  routingNetwork: () => req('/routing/network'),
  routingSolve: (body) => req('/routing/solve', { method: 'POST', body: JSON.stringify(body) }),
  routingAllPaths: (body) => req('/routing/all-paths', { method: 'POST', body: JSON.stringify(body) }),
  routingBenchmark: (body) => req('/routing/benchmark', { method: 'POST', body: JSON.stringify(body) }),
  routingMapMatch: (points) => req('/routing/map-match', { method: 'POST', body: JSON.stringify({ points }) }),
  routingReroute: (body) => req('/routing/reroute', { method: 'POST', body: JSON.stringify(body) }),
  routingGnnTraffic: (hour = 9.0, rainMmHr = 0.0) =>
    req(`/routing/gnn-traffic?hour=${hour}&rain_mm_hr=${rainMmHr}`),
  routingSnap: (lat, lon) => req(`/routing/snap?lat=${lat}&lon=${lon}`),
  routingGeocode: (q) => req(`/routing/geocode?q=${encodeURIComponent(q)}`),
  routingReverse: (lat, lon) => req(`/routing/reverse?lat=${lat}&lon=${lon}`),
  placesNearby: (lat, lon, category = 'all', spanDeg = 0.015) =>
    req(`/places/nearby?lat=${lat}&lon=${lon}&category=${encodeURIComponent(category)}&span_deg=${spanDeg}`),
  riskPredict: (body) => req('/risk/predict', { method: 'POST', body: JSON.stringify(body) }),
  riskRoute: (body) => req('/risk/route', { method: 'POST', body: JSON.stringify(body) }),
}

const CACHE_KEY = 'safemiles_corridor_v1'

export function saveCorridorCache(data) {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify({ ...data, savedAt: Date.now() }))
  } catch {
    /* quota */
  }
}

export function loadCorridorCache() {
  try {
    const raw = localStorage.getItem(CACHE_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}
