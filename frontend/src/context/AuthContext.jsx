import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AuthContext } from './auth-context'
import { AUTH_EXPIRED_EVENT, getVendorProfile } from '../api/vendorApi'
import { endRememberedSession, resumeRememberedSession } from '../api/auth'
import { isInstalledApp } from '../utils/installedApp'

const AUTH_KEY = 'vendor-onboarding-auth'



// The session lives in this browser tab only (sessionStorage, 2026-11-16): closing the tab or the browser ends it, so every
// new visit signs in again through the security check. A session kept by an earlier version in localStorage (which
// survived closing the browser and skipped the login page) is removed and no longer counts.
try { localStorage.removeItem(AUTH_KEY) } catch { /* storage blocked: nothing kept there */ }

// A stored session without a token is from before vendor sign-in was token based, so it no longer counts.
function readStoredUser() {
  try {
    const stored = JSON.parse(sessionStorage.getItem(AUTH_KEY))
    return stored?.token ? stored : null
  } catch { return null }
}

// The signed-in vendor. `profile` is their own record from the server and carries `stage`
// (draft, returned, maker_review, checker_review, approved, rejected, active), which decides what they can use.
export function AuthProvider({ children }) {
  const [user, setUser] = useState(readStoredUser)
  const [profile, setProfile] = useState(null)
  const [profileLoading, setProfileLoading] = useState(() => Boolean(readStoredUser()))
  const signedOut = useRef(false) // set by sign-out: the remember-me cookie must not sign the customer straight back in

  const logout = useCallback(() => {
    // Read the tab's token before it is cleared: the server frees the account by that session.
    const token = readStoredUser()?.token || ''
    signedOut.current = true
    endRememberedSession(token) // frees the account for another device and clears the remember-me cookie
    try { sessionStorage.removeItem(AUTH_KEY) } catch { /* storage blocked */ }
    setUser(null)
    setProfile(null)
    setProfileLoading(false)
  }, [])

  const login = useCallback(({ email, vendorId, token, profile: vendorProfile = null }) => {
    signedOut.current = false
    const nextUser = { email, role: 'user', vendor_id: vendorId, token }
    try { sessionStorage.setItem(AUTH_KEY, JSON.stringify(nextUser)) } catch { /* storage blocked: signed in until reload */ }
    setUser(nextUser)
    setProfile(vendorProfile)
    setProfileLoading(false)
  }, [])

  const refreshProfile = useCallback(async () => {
    const fresh = await getVendorProfile()
    setProfile(fresh)
    return fresh
  }, [])

  // The installed app (opened from the home screen) stays signed in: with no session in this tab, the remember-me cookie signs the
  // customer in again. In a browser tab the sign-in page is still shown, as before.
  useEffect(() => {
    if (user || signedOut.current || !isInstalledApp()) return undefined
    let ignore = false
    resumeRememberedSession()
      .then((data) => { if (!ignore && data?.token) login({ email: data.email, vendorId: data.vendor_id, token: data.token }) })
      .catch(() => {})
    return () => { ignore = true }
  }, [user, login])

  // After a page reload only the token is stored, so the vendor's record (and stage) is loaded again.
  useEffect(() => {
    if (!user || profile) return undefined
    let ignore = false
    setProfileLoading(true)
    getVendorProfile()
      .then((fresh) => { if (!ignore) setProfile(fresh) })
      .catch(() => {}) // a 401 signs the vendor out through AUTH_EXPIRED_EVENT; other errors leave them on the page
      .finally(() => { if (!ignore) setProfileLoading(false) })
    return () => { ignore = true }
  }, [user, profile])

  useEffect(() => {
    window.addEventListener(AUTH_EXPIRED_EVENT, logout)
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, logout)
  }, [logout])

  const value = useMemo(() => ({
    user,
    profile,
    stage: profile?.stage || null,
    profileLoading,
    isAuthenticated: Boolean(user),
    login,
    refreshProfile,
    updateProfile: setProfile,
    logout,
  }), [user, profile, profileLoading, login, refreshProfile, logout])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
