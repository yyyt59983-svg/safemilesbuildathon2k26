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
