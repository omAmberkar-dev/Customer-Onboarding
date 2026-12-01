// The install prompt for the portal (Add to Home Screen / Install). Chrome, Edge and Android hand the browser's install
// offer to us as `beforeinstallprompt`; we keep it in memory (no storage) and show our own Install button. iPhone and iPad have
// no such offer, so they get a short guide instead (isIosDevice).
let deferred = null
const listeners = new Set()

function emit() {
  listeners.forEach((listener) => listener())
}

if (typeof window !== 'undefined') {
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault()
    deferred = event
    emit()
  })
  window.addEventListener('appinstalled', () => {
    deferred = null
    emit()
  })
}

export function subscribeInstallPrompt(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function getInstallPrompt() {
  return deferred
}

// Shows the browser's install dialog. Resolves to 'accepted', 'dismissed', or 'unavailable' when there is no offer.
export async function promptInstall() {
  if (!deferred) return 'unavailable'
  const offer = deferred
  offer.prompt()
  const choice = await offer.userChoice
  deferred = null
  emit()
  return choice.outcome
}

export function isIosDevice() {
  try {
    return /iphone|ipad|ipod/i.test(window.navigator.userAgent)
  } catch {
    return false
  }
}
