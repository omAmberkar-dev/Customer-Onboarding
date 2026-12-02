import { useEffect, useRef } from 'react'

// Starts a verification by itself, so no Verify button is needed. `ready` says the value is complete, passes the form's own checks and
// is neither verified, being verified nor already refused; `key` is the value (so a new value gets its own attempt). `run` starts the
// check. It is called once per value, after `delay` ms in which nothing changed: a value that is complete the moment the last key is
// pressed (a PAN) starts at once, one that could still grow (a bank account number, 6-17 digits) gets a longer pause.
// A value that was refused is not sent again until it changes: `ready` turning true again for the same key does nothing.
export default function useAutoVerify(key, ready, run, delay = 250) {
  const tried = useRef(undefined)
  const latestRun = useRef(run)
  useEffect(() => { latestRun.current = run })
  // A different value: whatever was tried before no longer counts (typing the old value back is a new attempt).
  useEffect(() => { if (tried.current !== key) tried.current = undefined }, [key])
  useEffect(() => {
    if (!ready || tried.current === key) return undefined
    const timer = setTimeout(() => {
      tried.current = key
      latestRun.current()
    }, delay)
    return () => clearTimeout(timer)
  }, [key, ready, delay])
}

// The same for a check that is not the form's own (the key individuals' PANs, the bank dialog): renders nothing.
export function AutoVerify({ valueKey, ready, run, delay }) {
  useAutoVerify(valueKey, ready, run, delay)
  return null
}
