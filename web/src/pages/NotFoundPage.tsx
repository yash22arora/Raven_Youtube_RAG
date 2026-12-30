import { Link } from 'react-router'
import { Button } from '@/components/ui/button'

export function NotFoundPage() {
  return (
    <div className="py-24 text-center">
      <h1 className="font-serif text-4xl">Page not found</h1>
      <p className="text-muted-foreground mt-3">That address does not lead anywhere.</p>
      <Button asChild className="mt-6 rounded-full">
        <Link to="/">Back to the library</Link>
      </Button>
    </div>
  )
}
