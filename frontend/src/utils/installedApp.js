// True when the app runs as an installed app (opened from the home screen / Install), not in a browser tab.
export function isInstalledApp() {
  try {
    return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true
  } catch { return false }
}
