import { ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { checkAdminToken } from '@/api/admin'
import { ApiError } from '@/api/client'
import { Button } from '@/components/ui/button'
import { setAdminToken, useAdminToken } from '@/lib/admin'

/** Admin mode: a token, checked once and kept in this browser. Nothing links here. */
export function AdminPage() {
  const token = useAdminToken()
  const [value, setValue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    const t = value.trim()
    if (!t) return
    setBusy(true)
    setError(null)
    try {
      await checkAdminToken(t)
      setAdminToken(t)
      setValue('')
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? 'That is not the admin token.'
          : err instanceof Error
            ? err.message
            : 'Could not check the token.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-md space-y-6 py-10">
      <h1 className="font-serif text-3xl font-medium">Admin</h1>
      {token ? (
        <div className="bg-card space-y-4 rounded-2xl border p-5">
          <p className="flex items-center gap-2 font-medium">
            <ShieldCheck className="text-primary size-5" aria-hidden /> Admin mode is on
          </p>
          <p className="text-muted-foreground text-sm text-pretty">
            Episodes with voices that still need a name show a &ldquo;Who is this?&rdquo; button,
            and names the pipeline applied show a &ldquo;Confirm names&rdquo; button. Visitors never
            see them.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button asChild className="rounded-full">
              <Link to="/admin/review">Review names</Link>
            </Button>
            <Button asChild variant="outline">
              <Link to="/">Go to the library</Link>
            </Button>
            <Button variant="outline" onClick={() => setAdminToken(null)}>
              Leave admin mode
            </Button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit} className="bg-card space-y-3 rounded-2xl border p-5">
          <label htmlFor="admin-token" className="text-sm font-medium">
            Admin token
          </label>
          <input
            id="admin-token"
            type="password"
            autoComplete="off"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? 'admin-error' : undefined}
            className="bg-background focus-visible:border-ring focus-visible:ring-ring/30 h-10 w-full rounded-xl border px-3 text-sm outline-none focus-visible:ring-[3px]"
          />
          {error && (
            <p id="admin-error" role="alert" className="text-destructive text-sm">
              {error}
            </p>
          )}
          <Button type="submit" disabled={busy || !value.trim()} className="rounded-full">
            Turn on admin mode
          </Button>
          <p className="text-muted-foreground text-xs text-pretty">
            The token stays in this browser and goes only to the admin endpoints.
          </p>
        </form>
      )}
    </div>
  )
}
