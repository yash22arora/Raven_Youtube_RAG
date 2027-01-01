import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { ApiError } from '@/api/client'
import { SpeakerCheckModal } from '@/components/SpeakerCheckModal'
import { useNameVoice, useVoices } from '@/hooks/useAdmin'

/** The brief is rebuilt in the background after a name; it is ready about this long after. */
export const BRIEF_REBUILD_MS = 30_000

interface Props {
  videoId: string
  videoTitle: string
  open: boolean
  onClose: () => void
}

/** Walks the admin through the unknown voices of an episode, one at a time. */
export function SpeakerCheckFlow({ videoId, videoTitle, open, onClose }: Props) {
  const qc = useQueryClient()
  const { data, error } = useVoices(videoId, open)
  const save = useNameVoice(videoId)
  const [skipped, setSkipped] = useState<string[]>([])
  const [saved, setSaved] = useState(0)
  const [conflict, setConflict] = useState<string | null>(null)
  const rebuild = useRef<ReturnType<typeof setTimeout> | null>(null)

  const queue = (data?.voices ?? []).filter((v) => !skipped.includes(v.label))
  const voice = queue[0]

  /** The check is over: say what happened and reset for the next time. */
  const finish = (savedCount: number) => {
    if (savedCount > 0) {
      toast.success('Saved. The summary is being rebuilt.')
      if (rebuild.current) clearTimeout(rebuild.current)
      // The rebuilt brief lands after about half a minute: look once more then.
      rebuild.current = setTimeout(
        () => void qc.invalidateQueries({ queryKey: ['video', videoId] }),
        BRIEF_REBUILD_MS,
      )
    }
    setSaved(0)
    setSkipped([])
    setConflict(null)
    onClose()
  }

  // Nothing to ask from the start, or the voices could not be loaded.
  useEffect(() => {
    if (!open) return
    if (error) {
      toast.error(error instanceof ApiError ? error.message : 'Could not load the voices.')
      onClose()
    } else if (data && data.voices.length === 0) {
      toast.info('No voices are waiting for a name.')
      onClose()
    }
  }, [open, error, data, onClose])

  if (!open || !data || !voice) return null

  return (
    <SpeakerCheckModal
      key={voice.label}
      open
      onOpenChange={(o) => {
        if (!o) finish(saved)
      }}
      videoId={videoId}
      videoTitle={videoTitle}
      voice={voice}
      people={data.people}
      named={data.named}
      position={{ index: saved + skipped.length + 1, total: data.voices.length + saved }}
      saving={save.isPending}
      conflict={conflict}
      onSkip={() => {
        if (queue.length <= 1) finish(saved)
        else {
          setConflict(null)
          setSkipped((s) => [...s, voice.label])
        }
      }}
      onSave={(name, samePerson) =>
        save.mutate(
          { label: voice.label, name, same_person: samePerson },
          {
            onSuccess: (view) => {
              setConflict(null)
              if (view.voices.every((v) => skipped.includes(v.label))) finish(saved + 1)
              else setSaved(saved + 1)
            },
            onError: (e) => {
              if (e instanceof ApiError && e.status === 409) setConflict(e.message)
              else if (e instanceof ApiError && e.status === 401) onClose()
              else toast.error(e instanceof Error ? e.message : 'Could not save the name.')
            },
          },
        )
      }
    />
  )
}
