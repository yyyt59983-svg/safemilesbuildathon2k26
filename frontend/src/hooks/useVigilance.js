import { useCallback, useEffect, useRef, useState } from 'react'
import { FaceLandmarker, FilesetResolver } from '@mediapipe/tasks-vision'

/**
 * Dual-sensor Proxi vigilance:
 * - Local MediaPipe FaceLandmarker (478 facial landmarks + ARKit eyeBlink blendshapes)
 * - Exact 6-point Eye Aspect Ratio (EAR) + sustained closure duration timer
 * - Fallback brightness/edge eye-closure heuristic if WebGL/model is unavailable
 * - DeviceMotion / synthetic IMU lateral weaving monitor
 */

const RIGHT_EYE = [33, 160, 158, 133, 153, 144]
const LEFT_EYE = [362, 385, 387, 263, 373, 380]

function lmDist(a, b) {
  return Math.hypot((a?.x || 0) - (b?.x || 0), (a?.y || 0) - (b?.y || 0))
}

function computeEyeEar(landmarks, idx) {
  const [p1, p2, p3, p4, p5, p6] = idx.map((k) => landmarks[k])
  if (!p1 || !p2 || !p3 || !p4 || !p5 || !p6) return 0.3
  const horiz = lmDist(p1, p4)
  if (horiz < 1e-5) return 0.3
  return (lmDist(p2, p6) + lmDist(p3, p5)) / (2.0 * horiz)
}

function drawEyeContour(ctx, landmarks, idx, color, cw, ch, vw, vh) {
  if (!landmarks) return
  const scale = Math.max(cw / vw, ch / vh)
  const ox = (cw - vw * scale) / 2
  const oy = (ch - vh * scale) / 2

  ctx.beginPath()
  idx.forEach((k, i) => {
    const pt = landmarks[k]
    if (!pt) return
    const x = ox + pt.x * vw * scale
    const y = oy + pt.y * vh * scale
    if (i === 0) ctx.moveTo(x, y)
    else ctx.lineTo(x, y)
  })
  ctx.closePath()
  ctx.strokeStyle = color
  ctx.lineWidth = 2.2
  ctx.stroke()

  ctx.fillStyle = color
  for (const k of idx) {
    const pt = landmarks[k]
    if (!pt) continue
    const x = ox + pt.x * vw * scale
    const y = oy + pt.y * vh * scale
    ctx.beginPath()
    ctx.arc(x, y, 2.2, 0, Math.PI * 2)
    ctx.fill()
  }
}

export function useVigilance({ enabled, simulateFatigue = false }) {
  const videoRef = useRef(null)
  const canvasRef = useRef(null)
  const offscreenRef = useRef(null)
  const landmarkerRef = useRef(null)

  const [ear, setEar] = useState(0.32)
  const [weaving, setWeaving] = useState(0)
  const [gazeSigma, setGazeSigma] = useState(0)
  const [level, setLevel] = useState(0)
  const [eyesClosed, setEyesClosed] = useState(false)
  const [closedMs, setClosedMs] = useState(0)
  const [faceDetected, setFaceDetected] = useState(false)
  const [engineStatus, setEngineStatus] = useState('standby')
  const [message, setMessage] = useState('Vigilance standby')
  const [camReady, setCamReady] = useState(false)

  const ayIntegral = useRef(0)
  const gazeSamples = useRef([])
  const smoothEarRef = useRef(0.32)
  const closedSinceRef = useRef(null)
  const openedSinceRef = useRef(null)
  const simStartRef = useRef(null)

  // Load MediaPipe FaceLandmarker from local public/mediapipe assets when enabled
  useEffect(() => {
    if (!enabled) return
    let cancelled = false

    ;(async () => {
      if (landmarkerRef.current) {
        setEngineStatus('mediapipe')
        return
      }
      setEngineStatus('loading')
      try {
        const vision = await FilesetResolver.forVisionTasks('/mediapipe/wasm')
        let lm
        try {
          lm = await FaceLandmarker.createFromOptions(vision, {
            baseOptions: {
              modelAssetPath: '/mediapipe/face_landmarker.task',
              delegate: 'GPU',
            },
            runningMode: 'VIDEO',
            numFaces: 1,
            outputFaceBlendshapes: true,
          })
        } catch {
          lm = await FaceLandmarker.createFromOptions(vision, {
            baseOptions: {
              modelAssetPath: '/mediapipe/face_landmarker.task',
              delegate: 'CPU',
            },
            runningMode: 'VIDEO',
            numFaces: 1,
            outputFaceBlendshapes: true,
          })
        }
        if (cancelled) {
          lm?.close?.()
          return
        }
        landmarkerRef.current = lm
        setEngineStatus('mediapipe')
      } catch {
        if (!cancelled) setEngineStatus('fallback')
      }
    })()

    return () => {
      cancelled = true
    }
  }, [enabled])

  // Open webcam stream
  useEffect(() => {
    if (!enabled) {
      setCamReady(false)
      setFaceDetected(false)
      setEyesClosed(false)
      setClosedMs(0)
      closedSinceRef.current = null
      openedSinceRef.current = null
      return
    }
    let stream
    let alive = true

    ;(async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } },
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
        setMessage('Camera unavailable — allow webcam or use Test Fatigue')
      }
    })()

    return () => {
      alive = false
      stream?.getTracks().forEach((t) => t.stop())
    }
  }, [enabled])

  // Real-time ~11 FPS FaceLandmarker eye-closure detection loop
  useEffect(() => {
    if (!enabled) return
    let lastTs = -1

    const id = setInterval(() => {
      const now = performance.now()
      const video = videoRef.current
      const canvas = canvasRef.current
      const landmarker = landmarkerRef.current

      if (simulateFatigue) {
        if (!simStartRef.current) simStartRef.current = now
        const dur = Math.round(now - simStartRef.current + 900)
        setEar(0.13)
        setEyesClosed(true)
        setClosedMs(dur)
        setFaceDetected(true)
        if (canvas && video) {
          canvas.width = canvas.clientWidth || 320
          canvas.height = canvas.clientHeight || 200
          const ctx = canvas.getContext('2d')
          ctx.clearRect(0, 0, canvas.width, canvas.height)
        }
        return
      }
      simStartRef.current = null

      if (!video || !canvas || video.readyState < 2 || !video.videoWidth) {
        return
      }

      const vw = video.videoWidth
      const vh = video.videoHeight
      const cw = canvas.clientWidth || vw
      const ch = canvas.clientHeight || vh
      if (canvas.width !== cw || canvas.height !== ch) {
        canvas.width = cw
        canvas.height = ch
      }
      const ctx = canvas.getContext('2d')
      ctx.clearRect(0, 0, cw, ch)

      let measuredEar = null
      let closedNow = false

      if (landmarker) {
        const ts = Math.max(Math.round(now), lastTs + 1)
        lastTs = ts
        const res = landmarker.detectForVideo(video, ts)
        const lm = res?.faceLandmarks?.[0]
        if (lm) {
          setFaceDetected(true)
          const lEar = computeEyeEar(lm, LEFT_EYE)
          const rEar = computeEyeEar(lm, RIGHT_EYE)
          const geomEar = (lEar + rEar) / 2.0

          let avgBlink = 0.0
          const cats = res?.faceBlendshapes?.[0]?.categories
          if (cats?.length) {
            const bL = cats.find((c) => c.categoryName === 'eyeBlinkLeft')?.score ?? 0
            const bR = cats.find((c) => c.categoryName === 'eyeBlinkRight')?.score ?? 0
            avgBlink = (bL + bR) / 2.0
          }

          // Blend geometric EAR and ARKit eyeBlink blendshapes for high accuracy with/without glasses
          const blinkEar = 0.34 - avgBlink * 0.23
          const rawEar = cats?.length ? Math.min(geomEar, blinkEar) : geomEar
          smoothEarRef.current = smoothEarRef.current * 0.35 + rawEar * 0.65
          measuredEar = Number(smoothEarRef.current.toFixed(3))

          closedNow = avgBlink >= 0.48 || geomEar < 0.205 || smoothEarRef.current < 0.205

          const color = closedNow
            ? (closedSinceRef.current && now - closedSinceRef.current > 1000 ? '#ff3b30' : '#ffd60a')
            : '#30d158'
          drawEyeContour(ctx, lm, LEFT_EYE, color, cw, ch, vw, vh)
          drawEyeContour(ctx, lm, RIGHT_EYE, color, cw, ch, vw, vh)
        } else {
          setFaceDetected(false)
        }
      } else {
        // Offline center-crop luminance contrast fallback if WASM fails to initialize
        if (!offscreenRef.current) offscreenRef.current = document.createElement('canvas')
        const oc = offscreenRef.current
        oc.width = 160
        oc.height = 120
        const octx = oc.getContext('2d', { willReadFrequently: true })
        octx.drawImage(video, 0, 0, 160, 120)
        const img = octx.getImageData(48, 34, 64, 24).data
        let sum = 0
        let sumSq = 0
        const cnt = img.length / 4
        for (let i = 0; i < img.length; i += 4) {
          const g = 0.299 * img[i] + 0.587 * img[i + 1] + 0.114 * img[i + 2]
          sum += g
          sumSq += g * g
        }
        const mean = sum / cnt
        const sd = Math.sqrt(Math.max(0, sumSq / cnt - mean * mean))
        measuredEar = Math.min(0.38, Math.max(0.11, 0.11 + sd / 95))
        closedNow = measuredEar < 0.205
      }

      if (measuredEar != null) {
        setEar(measuredEar)
        gazeSamples.current.push(measuredEar)
        if (gazeSamples.current.length > 30) gazeSamples.current.shift()
        const gMean = gazeSamples.current.reduce((a, b) => a + b, 0) / gazeSamples.current.length
        const sigma = Math.sqrt(
          gazeSamples.current.reduce((a, b) => a + (b - gMean) ** 2, 0) / gazeSamples.current.length,
        )
        setGazeSigma(sigma)
      }

      if (closedNow) {
        openedSinceRef.current = null
        if (!closedSinceRef.current) closedSinceRef.current = now
        setEyesClosed(true)
        setClosedMs(Math.round(now - closedSinceRef.current))
      } else {
        // Require ~180ms of open eyes before clearing closure timer so momentary micro-twitches don't reset alarm
        if (!openedSinceRef.current) openedSinceRef.current = now
        if (!closedSinceRef.current || now - openedSinceRef.current > 180) {
          closedSinceRef.current = null
          setEyesClosed(false)
          setClosedMs(0)
        }
      }
    }, 90)

    return () => clearInterval(id)
  }, [enabled, simulateFatigue])

  // IMU ~50Hz lateral weave tracker
  useEffect(() => {
    if (!enabled) return
    let last = performance.now()

    const onMotion = (ev) => {
      const ay = ev.accelerationIncludingGravity?.y ?? ev.acceleration?.y ?? 0
      const now = performance.now()
      const dt = Math.min((now - last) / 1000, 0.05)
      last = now
      ayIntegral.current = ayIntegral.current * 0.98 + Math.abs(ay) * dt
      setWeaving(Number((ayIntegral.current * (1 + gazeSigma)).toFixed(2)))
    }

    const hasDM = 'DeviceMotionEvent' in window
    if (hasDM) {
      window.addEventListener('devicemotion', onMotion)
    }

    const synth = setInterval(() => {
      if (hasDM && ayIntegral.current > 0.05) return
      const noise = simulateFatigue ? 0.35 + Math.random() * 0.4 : 0.04 + Math.random() * 0.06
      ayIntegral.current = ayIntegral.current * 0.92 + noise * 0.05
      setWeaving(Number((ayIntegral.current * (1 + gazeSigma)).toFixed(2)))
    }, 20)

    return () => {
      window.removeEventListener('devicemotion', onMotion)
      clearInterval(synth)
    }
  }, [enabled, gazeSigma, simulateFatigue])

  // Duration-based eye-closure + IMU fatigue escalation
  useEffect(() => {
    if (!enabled) {
      setLevel(0)
      setMessage('Vigilance standby')
      return
    }
    let lvl = 0
    let msg = faceDetected ? 'Eyes open · Monitoring active' : camReady ? 'Center face in camera frame' : 'Monitoring standby'

    if (closedMs >= 550 || (simulateFatigue && ear < 0.2)) {
      lvl = 1
      msg = 'Warning: Eyes closing! Stay alert.'
    }
    if (closedMs >= 1100 || (ear < 0.145 && eyesClosed && closedMs >= 650) || weaving > 8) {
      lvl = 2
      msg = 'DROWSINESS ALERT: Eyes closed! Pull over & rest.'
    }
    if (closedMs >= 2200 || (ear < 0.12 && weaving > 12)) {
      lvl = 3
      msg = 'CRITICAL SIREN: Prolonged eye closure detected!'
    }
    if (lvl === 0 && weaving > 5) {
      lvl = 1
      msg = 'Level-1: Lateral lane weaving detected.'
    }
    setLevel(lvl)
    setMessage(msg)
  }, [enabled, ear, eyesClosed, closedMs, weaving, faceDetected, camReady, simulateFatigue])

  const resetFatigue = useCallback(() => {
    closedSinceRef.current = null
    openedSinceRef.current = null
    simStartRef.current = null
    smoothEarRef.current = 0.32
    setEar(0.32)
    setEyesClosed(false)
    setClosedMs(0)
    ayIntegral.current = 0
    setWeaving(0)
    setLevel(0)
  }, [])

  return {
    videoRef,
    canvasRef,
    ear,
    weaving,
    gazeSigma,
    level,
    eyesClosed,
    closedMs,
    faceDetected,
    engineStatus,
    message,
    camReady,
    resetFatigue,
  }
}
