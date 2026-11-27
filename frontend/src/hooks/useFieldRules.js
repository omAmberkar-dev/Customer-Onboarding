import { useEffect, useState } from 'react'
import { getFieldRules } from '../api/vendorApi'

// The customer's field rules from the server (GET /vendors/me/field-rules), or null until they arrive or when the route is not
// there: callers then keep the built-in field map (utils/rejectionFields.js).
export default function useFieldRules() {
  const [rules, setRules] = useState(null)
  useEffect(() => {
    let ignore = false
    Promise.resolve(getFieldRules())
      .then((loaded) => { if (!ignore && Array.isArray(loaded)) setRules(loaded) })
      .catch(() => {})
    return () => { ignore = true }
  }, [])
  return rules
}
