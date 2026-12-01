import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'

/**
 * Real-time browser GPS tracker + HMM road snapping.
 * Uses navigator.geolocation.watchPosition with high accuracy and maps incoming
 * coordinates onto the SafeMiles road network via /routing/snap & /routing/map-match.
 */
export function useRealtimeGps({ enabled, onGpsUpdate }) {
  const [status, setStatus] = useState('idle') // idle | searching | locked | error | unsupported
  const [error, setError] = useState(null)
  const [accuracyM, setAccuracyM] = useState(null)
  const [snappedInfo, setSnappedInfo] = useState(null)
  const watchIdRef = useRef(null)
  const traceRef = useRef([])
  const lastSnapAtRef = useRef(0)
  const onUpdateRef = useRef(onGpsUpdate)
  onUpdateRef.current = onGpsUpdate

  const processFix = useCallback(async (coords) => {
    const lat = coords.latitude
    const lon = coords.longitude
    const acc = coords.accuracy ?? null
    const rawSpeed = coords.speed != null && Number.isFinite(coords.speed) ? Math.max(0, coords.speed) : 0
    const rawHeading = coords.heading != null && Number.isFinite(coords.heading) ? coords.heading : null

    setAccuracyM(acc)
    setStatus('locked')
    setError(null)

    traceRef.current.push([lat, lon])
    if (traceRef.current.length > 8) traceRef.current.shift()

    const now = Date.now()
    let snapped = null
    if (now - lastSnapAtRef.current >= 900) {
      lastSnapAtRef.current = now
      try {
        if (traceRef.current.length >= 2) {
          const hmm = await api.routingMapMatch(traceRef.current)
          const lastPt = hmm.matched_points?.[hmm.matched_points.length - 1]
          if (lastPt) {
            snapped = {
              lat: lastPt.snapped_lat,
              lon: lastPt.snapped_lon,
              road_name: lastPt.road_name,
              edge_id: lastPt.edge_id,
              offset_m: lastPt.offset_m,
              bearing_deg: lastPt.bearing_deg,
              node_id: null,
            }
          }
        }
        const snapPt = await api.routingSnap(lat, lon)
        snapped = {
          lat: snapped?.lat ?? snapPt.snapped_lat,
          lon: snapped?.lon ?? snapPt.snapped_lon,
          road_name: snapped?.road_name ?? snapPt.road_name,
          edge_id: snapped?.edge_id ?? snapPt.edge_id,
          offset_m: snapped?.offset_m ?? snapPt.offset_m,
          bearing_deg: snapped?.bearing_deg ?? snapPt.bearing_deg,
          node_id: snapPt.node_id,
          node_name: snapPt.node_name,
        }
        setSnappedInfo(snapped)
      } catch {
        // Fallback to raw GPS if backend unreachable
      }
    }

    onUpdateRef.current?.({
      rawLat: lat,
      rawLon: lon,
      latitude: snapped?.lat ?? lat,
      longitude: snapped?.lon ?? lon,
      heading: rawHeading ?? snapped?.bearing_deg ?? 0,
      speedMps: rawSpeed,
      speedKmh: rawSpeed * 3.6,
      accuracyM: acc,
      snapped,
    })
  }, [])

  useEffect(() => {
    if (!enabled) {
      if (watchIdRef.current != null && 'geolocation' in navigator) {
        navigator.geolocation.clearWatch(watchIdRef.current)
        watchIdRef.current = null
      }
      setStatus('idle')
      return
    }

    if (!('geolocation' in navigator)) {
      setStatus('unsupported')
      setError('Geolocation API unavailable in this browser')
      return
    }

    setStatus('searching')
    setError(null)
    watchIdRef.current = navigator.geolocation.watchPosition(
      (pos) => {
        processFix(pos.coords)
      },
      (err) => {
        setStatus('error')
        setError(err.message || 'Location permission denied or unavailable')
      },
      {
        enableHighAccuracy: true,
        maximumAge: 1000,
        timeout: 12000,
      },
    )

    return () => {
      if (watchIdRef.current != null && 'geolocation' in navigator) {
        navigator.geolocation.clearWatch(watchIdRef.current)
        watchIdRef.current = null
      }
    }
  }, [enabled, processFix])

  const requestOnce = useCallback(() => {
    if (!('geolocation' in navigator)) {
      setStatus('unsupported')
      return
    }
    setStatus('searching')
    navigator.geolocation.getCurrentPosition(
      (pos) => processFix(pos.coords),
      (err) => {
        setStatus('error')
        setError(err.message || 'Location unavailable')
      },
      { enableHighAccuracy: true, timeout: 10000 },
    )
  }, [processFix])

  return {
    status,
    error,
    accuracyM,
    snappedInfo,
    requestOnce,
  }
}
