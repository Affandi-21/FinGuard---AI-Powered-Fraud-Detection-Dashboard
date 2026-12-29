// Pages live behind the # of the address (#/alerts?status=open), so reload, back and bookmarks work.
import { useSyncExternalStore } from 'react'

const subscribe = (f: () => void) => { addEventListener('hashchange', f); return () => removeEventListener('hashchange', f) }

export function useRoute() {
  const hash = useSyncExternalStore(subscribe, () => location.hash)
  const [path, query] = hash.replace(/^#\/?/, '').split('?')
  return { parts: path.split('/').filter(Boolean), query: new URLSearchParams(query) }
}
export const go = (path: string) => { location.hash = '/' + path }

/** Filters of a list, kept in the address. Changing a filter returns to the first page. */
export function useFilters(page: string) {
  const { query } = useRoute()
  const set = (name: string, value: string) => {
    const next = new URLSearchParams(query)
    if (value) next.set(name, value)
    else next.delete(name)
    if (name !== 'page') next.delete('page')
    history.replaceState(null, '', `#/${page}${next.size ? `?${next}` : ''}`)
    dispatchEvent(new HashChangeEvent('hashchange'))
  }
  return { get: (name: string) => query.get(name) ?? '', set, page: Math.max(1, Number(query.get('page')) || 1) }
}
