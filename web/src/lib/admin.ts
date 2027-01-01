import { useSyncExternalStore } from 'react'

const KEY = 'raven-admin-token'
const listeners = new Set<() => void>()

/** localStorage can throw or come back empty (private windows), so the page works without it. */
function read(): string | null {
  try {
    return localStorage.getItem(KEY)
  } catch {
    return null
  }
}

let memory: string | null = read()

function emit() {
  for (const l of listeners) l()
}

export const getAdminToken = () => memory

export function setAdminToken(token: string | null) {
  memory = token
  try {
    if (token) localStorage.setItem(KEY, token)
    else localStorage.removeItem(KEY)
  } catch {
    /* kept in memory for this tab */
  }
  emit()
}

function subscribe(cb: () => void) {
  listeners.add(cb)
  const onStorage = (e: StorageEvent) => {
    if (e.key === KEY) {
      memory = read()
      cb()
    }
  }
  window.addEventListener('storage', onStorage)
  return () => {
    listeners.delete(cb)
    window.removeEventListener('storage', onStorage)
  }
}

/** The admin token, or null when not in admin mode. Only `/admin/...` calls ever send it. */
export const useAdminToken = () => useSyncExternalStore(subscribe, getAdminToken, () => null)
