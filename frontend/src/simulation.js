/**
 * Simulated NH-48 corridor drive (Khandala → Lonavala stretch)
 * for demo without GPS. Speeds ~70–90 km/h.
 */

export const DEMO_ROUTE = [
  [73.322743, 18.820893],
  [73.325087, 18.821101],
  [73.328392, 18.819172],
  [73.331026, 18.817232],
  [73.330911, 18.813409],
  [73.323905, 18.810759],
  [73.322317, 18.808118],
  [73.320475, 18.805674],
  [73.324747, 18.800544],
  [73.339441, 18.791098],
  [73.340999, 18.787309],
  [73.34754, 18.7853],
  [73.35108, 18.782361],
  [73.352478, 18.78055],
  [73.352468, 18.777805],
  [73.353452, 18.774791],
  [73.354042, 18.774052],
  [73.354421, 18.77114],
  [73.353105, 18.770545],
  [73.353277, 18.768398],
  [73.353822, 18.766609],
  [73.353254, 18.7661],
  [73.352996, 18.766412],
  [73.35289, 18.765028],
  [73.351846, 18.764372],
  [73.351357, 18.764318],
  [73.352318, 18.762349],
  [73.354004, 18.76211],
  [73.356081, 18.764085],
  [73.359783, 18.766157],
  [73.362144, 18.76958],
  [73.364801, 18.772819],
  [73.365021, 18.770487],
  [73.366988, 18.769683],
  [73.368322, 18.765038],
  [73.370108, 18.759961],
  [73.37243, 18.757377],
  [73.375605, 18.758284],
  [73.379695, 18.759514],
  [73.38307, 18.75974],
  [73.38664, 18.760002],
  [73.391441, 18.759702],
  [73.399563, 18.757286],
  [73.401418, 18.759173],
  [73.403788, 18.760473],
]

export function haversineM(a, b) {
  const R = 6371000
  const toR = (d) => (d * Math.PI) / 180
  const [lon1, lat1] = a
  const [lon2, lat2] = b
  const dLat = toR(lat2 - lat1)
  const dLon = toR(lon2 - lon1)
  const x =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toR(lat1)) * Math.cos(toR(lat2)) * Math.sin(dLon / 2) ** 2
  return 2 * R * Math.asin(Math.sqrt(x))
}

export function bearing(a, b) {
  const toR = (d) => (d * Math.PI) / 180
  const toD = (r) => (r * 180) / Math.PI
  const [lon1, lat1] = a
  const [lon2, lat2] = b
  const φ1 = toR(lat1)
  const φ2 = toR(lat2)
  const Δλ = toR(lon2 - lon1)
  const y = Math.sin(Δλ) * Math.cos(φ2)
  const x = Math.cos(φ1) * Math.sin(φ2) - Math.sin(φ1) * Math.cos(φ2) * Math.cos(Δλ)
  return (toD(Math.atan2(y, x)) + 360) % 360
}

function lerp(a, b, t) {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
}

function lerpAngle(current, target, alpha) {
  const diff = ((target - current + 540) % 360) - 180
  return (current + diff * alpha + 360) % 360
}

function cleanCoords(raw) {
  const src = raw && raw.length >= 2 ? raw : DEMO_ROUTE
  const out = [src[0]]
  for (let i = 1; i < src.length; i++) {
    if (haversineM(out[out.length - 1], src[i]) >= 1.5) {
      out.push(src[i])
    }
  }
  return out.length >= 2 ? out : src
}

export function createSimulator({ onUpdate, speedMps = 25, routeCoords = DEMO_ROUTE }) {
  let coords = cleanCoords(routeCoords)
  let seg = 0
  let segOffsetM = 0
  let smoothHdg = bearing(coords[0], coords[1])
  let raf = null
  let last = performance.now()
  let running = false

  const calcCumDist = (c) => {
    const cum = [0]
    for (let i = 0; i < c.length - 1; i++) {
      cum.push(cum[i] + haversineM(c[i], c[i + 1]))
    }
    return cum
  }
  let cumDist = calcCumDist(coords)

  const tick = (now) => {
    if (!running) return
    const dt = Math.min((now - last) / 1000, 0.1)
    last = now

    let advanceM = speedMps * dt
    while (advanceM > 0 && coords.length >= 2) {
      const a = coords[seg]
      const b = coords[seg + 1]
      const segLen = haversineM(a, b) || 1
      const remInSeg = segLen - segOffsetM
      if (advanceM < remInSeg) {
        segOffsetM += advanceM
        advanceM = 0
      } else {
        advanceM -= remInSeg
        seg += 1
        segOffsetM = 0
        if (seg >= coords.length - 1) {
          seg = 0
        }
      }
    }

    const p0 = coords[seg]
    const p1 = coords[Math.min(seg + 1, coords.length - 1)]
    const segLen = haversineM(p0, p1) || 1
    const frac = Math.min(1, Math.max(0, segOffsetM / segLen))
    const pos = lerp(p0, p1, frac)
    const targetHdg = bearing(p0, p1)
    smoothHdg = lerpAngle(smoothHdg, targetHdg, Math.min(1, dt * 6.5))
    const traveledM = cumDist[seg] + segOffsetM
    const totalM = cumDist[cumDist.length - 1] || 1

    onUpdate({
      longitude: pos[0],
      latitude: pos[1],
      heading: smoothHdg,
      speedMps,
      speedKmh: speedMps * 3.6,
      traveledM,
      remainingM: Math.max(0, totalM - traveledM),
      progress: Math.min(1, traveledM / totalM),
    })

    raf = requestAnimationFrame(tick)
  }

  return {
    start() {
      if (running) return
      running = true
      last = performance.now()
      raf = requestAnimationFrame(tick)
    },
    stop() {
      running = false
      if (raf) cancelAnimationFrame(raf)
    },
    setSpeed(mps) {
      speedMps = mps
    },
    setRoute(nextCoords) {
      if (nextCoords && nextCoords.length >= 2) {
        coords = cleanCoords(nextCoords)
        cumDist = calcCumDist(coords)
        seg = 0
        segOffsetM = 0
        smoothHdg = bearing(coords[0], coords[1])
      }
    },
    get running() {
      return running
    },
  }
}
