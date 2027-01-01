import { Check, Loader2, Play, X } from 'lucide-react'
import { useState } from 'react'
import { ApiError } from '@/api/client'
import type { ProbableVoice } from '@/api/types'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Button } from '@/components/ui/button'
import { useVoiceVerdict } from '@/hooks/useAdmin'

interface Props {
  videoId: string
  voice: ProbableVoice
  /** The episode's title, when the row is not already inside that episode. */
  title?: string
}

const why = (v: ProbableVoice) =>
  v.method === 'voice'
    ? 'Its voice matches their saved voice profile.'
    : (v.reason ?? 'The pipeline guessed this from the title and what the voice says.')

/** One name the pipeline applied: listen, then Confirm (verified) or Wrong (back to unknown). */
export function ProbableVoiceRow({ videoId, voice, title }: Props) {
  const [playing, setPlaying] = useState(false)
  const verdict = useVoiceVerdict(videoId)
  const busy = verdict.isPending
  const decide = (v: 'confirm' | 'reject') =>
    verdict.mutate({ label: voice.label, verdict: v, name: voice.name })
  const failed = verdict.error
    ? verdict.error instanceof ApiError
      ? verdict.error.message
      : 'Could not save that.'
    : null

  return (
    <li className="bg-card space-y-3 rounded-2xl border p-4">
      {title && <p className="text-muted-foreground text-sm text-pretty">{title}</p>}
      <div className="flex items-start gap-3">
        <PersonAvatar name={voice.name} className="size-9 text-xs" />
        <div className="min-w-0 flex-1">
          <p className="font-medium">{voice.name}</p>
          <p className="text-muted-foreground text-sm text-pretty">{why(voice)}</p>
          {voice.confidence !== null && (
            <p className="text-muted-foreground tabular text-xs">
              {Math.round(voice.confidence * 100)}% sure
            </p>
          )}
        </div>
      </div>

      {playing && voice.clip && (
        <div className="bg-muted aspect-video overflow-hidden rounded-xl border">
          <iframe
            title={`Clip of ${voice.label}`}
            src={`https://www.youtube-nocookie.com/embed/${videoId}?start=${Math.floor(voice.clip.start)}&end=${Math.ceil(voice.clip.end)}&autoplay=1&rel=0&modestbranding=1`}
            className="size-full"
            allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
            referrerPolicy="strict-origin-when-cross-origin"
          />
        </div>
      )}

      {failed && (
        <p role="alert" className="text-destructive text-sm">
          {failed}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {voice.clip && !playing && (
          <Button variant="outline" size="sm" onClick={() => setPlaying(true)}>
            <Play aria-hidden /> Play clip
          </Button>
        )}
        <div className="ml-auto flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            aria-label={`Wrong: ${voice.name}`}
            onClick={() => decide('reject')}
          >
            <X aria-hidden /> Wrong
          </Button>
          <Button
            size="sm"
            className="rounded-full"
            disabled={busy}
            aria-label={`Confirm ${voice.name}`}
            onClick={() => decide('confirm')}
          >
            {busy ? <Loader2 className="animate-spin" aria-hidden /> : <Check aria-hidden />}
            Confirm
          </Button>
        </div>
      </div>
    </li>
  )
}
