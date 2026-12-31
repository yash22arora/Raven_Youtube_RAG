import { TriangleAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'

export function ErrorState({
  title = 'Something went wrong',
  message,
  onRetry,
}: {
  title?: string
  message: string
  onRetry?: () => void
}) {
  return (
    <div role="alert" className="bg-card rounded-2xl border p-8 text-center">
      <TriangleAlert className="text-destructive mx-auto size-7" aria-hidden />
      <h2 className="mt-3 font-serif text-xl">{title}</h2>
      <p className="text-muted-foreground mx-auto mt-1 max-w-md text-sm">{message}</p>
      {onRetry && (
        <Button variant="outline" className="mt-5 rounded-full" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  )
}
