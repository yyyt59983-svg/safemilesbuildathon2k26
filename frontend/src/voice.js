/** Priority voice HUD — ducks overlapping speech, critical preempts lower. */

const PRIORITY = { critical: 3, hazard: 2, info: 1 }

let currentPriority = 0
let speaking = false

export function speak(text, level = 'info') {
  if (!('speechSynthesis' in window) || !text) return
  const p = PRIORITY[level] ?? 1

  if (speaking && p < currentPriority) return

  if (speaking && p >= currentPriority) {
    window.speechSynthesis.cancel()
  }

  const u = new SpeechSynthesisUtterance(text)
  u.rate = 1.05
  u.pitch = level === 'critical' ? 0.9 : 1
  u.volume = level === 'critical' ? 1 : 0.9
  u.lang = 'en-IN'

  currentPriority = p
  speaking = true

  u.onend = () => {
    speaking = false
    currentPriority = 0
  }
  u.onerror = () => {
    speaking = false
    currentPriority = 0
  }

  window.speechSynthesis.speak(u)
}

export function stopSpeech() {
  if ('speechSynthesis' in window) {
    window.speechSynthesis.cancel()
    speaking = false
    currentPriority = 0
  }
}

let audioCtx = null

function getAudioCtx() {
  const Ctx = window.AudioContext || window.webkitAudioContext
  if (!Ctx) return null
  if (!audioCtx) audioCtx = new Ctx()
  if (audioCtx.state === 'suspended') {
    audioCtx.resume().catch(() => {})
  }
  return audioCtx
}

export function unlockAudio() {
  try {
    getAudioCtx()
  } catch {
    /* ignore */
  }
}

export function playDrowsySiren(level = 2) {
  try {
    const ctx = getAudioCtx()
    if (!ctx) return
    const now = ctx.currentTime
    const pulses = level >= 3 ? 3 : level >= 2 ? 2 : 1
    for (let i = 0; i < pulses; i++) {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = level >= 2 ? 'sawtooth' : 'triangle'
      const t0 = now + i * 0.22
      osc.frequency.setValueAtTime(level >= 3 ? 980 : level >= 2 ? 840 : 660, t0)
      osc.frequency.linearRampToValueAtTime(level >= 2 ? 1180 : 760, t0 + 0.14)
      gain.gain.setValueAtTime(0.001, t0)
      gain.gain.exponentialRampToValueAtTime(level >= 2 ? 0.24 : 0.14, t0 + 0.02)
      gain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.18)
      osc.connect(gain)
      gain.connect(ctx.destination)
      osc.start(t0)
      osc.stop(t0 + 0.19)
    }
  } catch {
    /* ignore */
  }
}

let activeSiren = null

export function startContinuousSiren(level = 2) {
  try {
    const ctx = getAudioCtx()
    if (!ctx) return
    if (activeSiren) {
      // Update sweep intensity smoothly when escalating from level 2 -> 3
      activeSiren.lfo.frequency.setTargetAtTime(level >= 3 ? 3.4 : 2.3, ctx.currentTime, 0.05)
      activeSiren.gain.gain.setTargetAtTime(level >= 3 ? 0.28 : 0.2, ctx.currentTime, 0.05)
      return
    }

    const now = ctx.currentTime
    const osc = ctx.createOscillator()
    const lfo = ctx.createOscillator()
    const lfoGain = ctx.createGain()
    const masterGain = ctx.createGain()

    osc.type = 'sawtooth'
    osc.frequency.setValueAtTime(920, now)

    lfo.type = 'sine'
    lfo.frequency.setValueAtTime(level >= 3 ? 3.4 : 2.3, now)
    lfoGain.gain.setValueAtTime(260, now) // sweeps 660Hz <-> 1180Hz smoothly

    masterGain.gain.setValueAtTime(0.001, now)
    masterGain.gain.exponentialRampToValueAtTime(level >= 3 ? 0.28 : 0.2, now + 0.08)

    lfo.connect(lfoGain)
    lfoGain.connect(osc.frequency)
    osc.connect(masterGain)
    masterGain.connect(ctx.destination)

    osc.start(now)
    lfo.start(now)
    activeSiren = { osc, lfo, lfoGain, gain: masterGain }
  } catch {
    /* ignore */
  }
}

export function stopContinuousSiren() {
  if (!activeSiren) return
  try {
    const ctx = getAudioCtx()
    const s = activeSiren
    activeSiren = null
    if (ctx) {
      const now = ctx.currentTime
      s.gain.gain.setTargetAtTime(0.0001, now, 0.03)
      setTimeout(() => {
        try {
          s.osc.stop()
          s.lfo.stop()
          s.osc.disconnect()
          s.lfo.disconnect()
          s.lfoGain.disconnect()
          s.gain.disconnect()
        } catch {
          /* ignore */
        }
      }, 90)
    } else {
      s.osc.stop()
      s.lfo.stop()
    }
  } catch {
    activeSiren = null
  }
}
