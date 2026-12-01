import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Dual-sensor vigilance:
 * - Webcam EAR approximation via brightness/contrast of eye regions (lightweight)
 * - DeviceMotion / synthetic IMU weaving at ~50Hz target
 *
 * Full MediaPipe Face Mesh can be swapped in; this keeps thermal load low for demo.
 */

function estimateEarFromFrame(ctx, w, h) {
  // Sample upper-face strip; closed eyes → lower variance in mid-face band
  const image = ctx.getImageData(0, Math.floor(h * 0.28), w, Math.floor(h * 0.22))
  const data = image.data
  let sum = 0
  let sumSq = 0
  const n = data.length / 4
  for (let i = 0; i < data.length; i += 16) {
    const g = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]
    sum += g
    sumSq += g * g
  }
  const count = Math.max(1, Math.floor(n / 4))
  const mean = sum / count
  const variance = sumSq / count - mean * mean
  // Map variance to EAR-like 0.12–0.38
  const ear = Math.min(0.4, Math.max(0.1, 0.12 + Math.sqrt(Math.max(0, variance)) / 80))
  return ear
}

export function useVigilance({ enabled, simulateFatigue = false }) {
  const videoRef = useRef(null)
  const canvasRef = useRef(null)
  const [ear, setEar] = useState(0.32)
  const [weaving, setWeaving] = useState(0)
  const [gazeSigma, setGazeSigma] = useState(0)
  const [level, setLevel] = useState(0)
  const [message, setMessage] = useState('Vigilance standby')
  const [camReady, setCamReady] = useState(false)
  const ayIntegral = useRef(0)
  const gazeSamples = useRef([])

  useEffect(() => {
    if (!enabled) return
    let stream
    let alive = true

    ;(async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: 'user', width: 480, height: 360 },
          audio: false,
        })
        if (!alive) {
          stream.getTracks().forEach((t) => t.stop())
          return
        }
        if (videoRef.current) {
          videoRef.current.srcObject = stream
          await videoRef.current.play()
          setCamReady(true)
        }
      } catch {
        setCamReady(false)
        setMessage('Camera unavailable — IMU + sim mode')
      }
    })()

    return () => {
      alive = false
      stream?.getTracks().forEach((t) => t.stop())
    }
  }, [enabled])

  // Vision loop ~6 FPS
  useEffect(() => {
    if (!enabled) return
    const id = setInterval(() => {
      const video = videoRef.current
      const canvas = canvasRef.current
      if (!video || !canvas || video.readyState < 2) {
        if (simulateFatigue) {
          setEar((e) => Math.max(0.1, e - 0.01))
        }
        return
      }
      const ctx = canvas.getContext('2d', { willReadFrequently: true })
      canvas.width = video.videoWidth || 320
      canvas.height = video.videoHeight || 240
      ctx.drawImage(video, 0, 0)
      let e = estimateEarFromFrame(ctx, canvas.width, canvas.height)
      if (simulateFatigue) e = Math.min(e, 0.16)
      setEar(e)
      gazeSamples.current.push(e)
      if (gazeSamples.current.length > 30) gazeSamples.current.shift()
      const mean = gazeSamples.current.reduce((a, b) => a + b, 0) / gazeSamples.current.length
      const sigma = Math.sqrt(
        gazeSamples.current.reduce((a, b) => a + (b - mean) ** 2, 0) / gazeSamples.current.length,
      )
      setGazeSigma(sigma)
    }, 160)
    return () => clearInterval(id)
  }, [enabled, simulateFatigue])

  // IMU ~50Hz
  useEffect(() => {
    if (!enabled) return
    let last = performance.now()

    const onMotion = (ev) => {
      const ay = ev.accelerationIncludingGravity?.y ?? ev.acceleration?.y ?? 0
      const now = performance.now()
      const dt = Math.min((now - last) / 1000, 0.05)
      last = now
      ayIntegral.current = ayIntegral.current * 0.98 + Math.abs(ay) * dt
      const w = ayIntegral.current * (1 + gazeSigma)
      setWeaving(Number(w.toFixed(2)))
    }

    const hasDM = 'DeviceMotionEvent' in window
    if (hasDM) {
      window.addEventListener('devicemotion', onMotion)
    }

    // Synthetic weave if no IMU (desktop)
    const synth = setInterval(() => {
      if (hasDM && ayIntegral.current > 0.05) return
      const noise = simulateFatigue ? 0.35 + Math.random() * 0.4 : 0.05 + Math.random() * 0.08
      ayIntegral.current = ayIntegral.current * 0.92 + noise * 0.05
      setWeaving(Number((ayIntegral.current * (1 + gazeSigma)).toFixed(2)))
    }, 20)

    return () => {
      window.removeEventListener('devicemotion', onMotion)
      clearInterval(synth)
    }
  }, [enabled, gazeSigma, simulateFatigue])

  // Local escalation (mirrors backend heuristic)
  useEffect(() => {
    let lvl = 0
    let msg = 'Vigilance nominal'
    if (ear < 0.2) {
      lvl = 1
      msg = 'Level-1: Micro-sleep risk — eyes closing.'
    }
    if (ear < 0.15 || weaving > 8) {
      lvl = 2
      msg = 'Level-2: Critical fatigue / lane weave.'
    }
    if (ear < 0.12 && weaving > 12) {
      lvl = 3
      msg = 'Level-3: Cabin siren — rest immediately.'
    }
    if (lvl === 0 && weaving > 5) {
      lvl = 1
      msg = 'Level-1: Lateral weaving detected.'
    }
    setLevel(lvl)
    setMessage(msg)
  }, [ear, weaving])

  const resetFatigue = useCallback(() => {
    setEar(0.32)
    ayIntegral.current = 0
    setWeaving(0)
  }, [])

  return {
    videoRef,
    canvasRef,
    ear,
    weaving,
    gazeSigma,
    level,
    message,
    camReady,
    resetFatigue,
  }
}
