import { useEffect } from 'react'
import { toast } from 'sonner'
import { ApiError } from '@/api/client'
import { ProbableVoiceRow } from '@/components/ProbableVoiceRow'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useVoices } from '@/hooks/useAdmin'

interface Props {
  videoId: string
  open: boolean
  onClose: () => void
}

/** The names the pipeline applied to one episode, each to confirm or mark wrong. */
export function ConfirmNamesDialog({ videoId, open, onClose }: Props) {
  const { data, error } = useVoices(videoId, open)
  const probable = data?.probable ?? []

  useEffect(() => {
    if (!open) return
    if (error) {
      toast.error(error instanceof ApiError ? error.message : 'Could not load the names.')
      onClose()
    } else if (data && probable.length === 0) {
      onClose()
    }
  }, [open, error, data, probable.length, onClose])

  if (!open || probable.length === 0) return null

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[92dvh] max-w-lg flex-col gap-4 overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="font-serif text-2xl font-medium">Confirm names</DialogTitle>
          <DialogDescription>
            The pipeline named these voices on its own. Listen, then confirm each one or mark it
            wrong.
          </DialogDescription>
        </DialogHeader>
        <ul className="space-y-3">
          {probable.map((v) => (
            <ProbableVoiceRow key={v.label} videoId={videoId} voice={v} />
          ))}
        </ul>
      </DialogContent>
    </Dialog>
  )
}
