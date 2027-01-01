import { Loader2 } from 'lucide-react'
import { useId, useState } from 'react'
import type { VoiceToCheck } from '@/api/types'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { cn } from '@/lib/utils'

export type SpeakerCheckChoice = { kind: 'name'; name: string } | { kind: 'unsure' }

interface Props {
  open: boolean
  /** Closing (Cancel, Escape) stops the whole check. */
  onOpenChange: (o: boolean) => void
  videoId: string
  videoTitle: string
  voice: VoiceToCheck
  /** Everyone the title, description and chapters name. */
  people: string[]
  /** Already on a voice of this video: not offered again. */
  named: string[]
  /** "Voice 1 of 2". */
  position?: { index: number; total: number }
  saving?: boolean
  /** The server's 409: this name is already on another voice. */
  conflict?: string | null
  /** A name to send. `samePerson` answers a conflict: one person split in two voices. */
  onSave: (name: string, samePerson: boolean) => void
  /** "Not sure": nothing is sent, the voice stays unknown. */
  onSkip: () => void
}

type Pick = 'proposed' | `person:${string}` | 'other' | 'unsure'

/** One voice at a time. The parent gives it a `key` per voice so the choice starts empty. */
export function SpeakerCheckModal({
  open,
  onOpenChange,
  videoId,
  videoTitle,
  voice,
  people,
  named,
  position,
  saving,
  conflict,
  onSave,
  onSkip,
}: Props) {
  const [pick, setPick] = useState<Pick | null>(null)
  const [other, setOther] = useState('')
  const group = useId()

  const proposed = voice.suggested_name
  const others = people.filter((p) => p !== proposed && !named.includes(p))
  const share = Math.round(voice.share * 100)

  const chosen =
    pick === 'proposed'
      ? proposed
      : pick?.startsWith('person:')
        ? pick.slice(7)
        : pick === 'other'
          ? other.trim()
          : null
  const canSave = pick === 'unsure' || (chosen !== null && chosen.length > 0)

  const save = () => {
    if (pick === 'unsure') onSkip()
    else if (chosen) onSave(chosen, false)
  }

  const options: { value: Pick; label: string; name?: string; hint?: string }[] = [
    ...(proposed
      ? [{ value: 'proposed' as Pick, label: proposed, name: proposed, hint: 'Proposed' }]
      : []),
    ...others.map((p) => ({
      value: `person:${p}` as Pick,
      label: p,
      name: p,
      hint: 'Named in the episode',
    })),
    { value: 'other', label: 'Someone else' },
    { value: 'unsure', label: 'Not sure', hint: 'Keeps the voice unknown' },
  ]

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[92dvh] max-w-lg flex-col gap-5 overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="font-serif text-2xl font-medium">Who is this?</DialogTitle>
          <DialogDescription>
            Listen to the clip, then say who is speaking. Your answer fixes every line of this voice
            in this episode.
            {position && position.total > 1 && (
              <span className="text-foreground mt-1 block font-medium">
                Voice {position.index} of {position.total}
              </span>
            )}
          </DialogDescription>
        </DialogHeader>

        {voice.clip ? (
          <div className="bg-muted aspect-video shrink-0 overflow-hidden rounded-xl border">
            <iframe
              key={voice.label}
              title={`Clip of ${voice.label} from ${videoTitle}`}
              src={`https://www.youtube-nocookie.com/embed/${videoId}?start=${Math.floor(voice.clip.start)}&end=${Math.ceil(voice.clip.end)}&rel=0&modestbranding=1`}
              className="size-full"
              allow="encrypted-media; picture-in-picture; fullscreen"
              referrerPolicy="strict-origin-when-cross-origin"
              loading="lazy"
            />
          </div>
        ) : (
          <p className="bg-muted text-muted-foreground rounded-xl border px-4 py-3 text-sm">
            There is no clean clip of this voice. Use the proposed name and the episode to decide,
            or pick Not sure.
          </p>
        )}

        <p className="text-muted-foreground tabular text-sm">
          This voice speaks {share < 1 ? 'under 1' : share}% of the episode.
        </p>

        <fieldset className="space-y-2" disabled={saving}>
          <legend className="sr-only">Who is speaking</legend>
          {options.map((o) => (
            <label
              key={o.value}
              className={cn(
                'has-[:focus-visible]:ring-ring flex cursor-pointer items-center gap-3 rounded-xl border px-3 py-2.5 transition-colors has-[:focus-visible]:ring-[3px]',
                pick === o.value ? 'border-primary bg-accent' : 'hover:bg-muted',
              )}
            >
              <input
                type="radio"
                name={group}
                value={o.value}
                checked={pick === o.value}
                onChange={() => setPick(o.value)}
                className="accent-[var(--primary)]"
              />
              {o.name && <PersonAvatar name={o.name} />}
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{o.label}</span>
                {o.value === 'proposed' && voice.reason && (
                  <span className="text-muted-foreground block text-xs text-pretty">
                    {voice.reason}
                  </span>
                )}
              </span>
              {o.hint && <span className="text-muted-foreground shrink-0 text-xs">{o.hint}</span>}
            </label>
          ))}
          {pick === 'other' && (
            <input
              autoFocus
              value={other}
              onChange={(e) => setOther(e.target.value)}
              placeholder="Type their name"
              aria-label="Their name"
              className="bg-card focus-visible:border-ring focus-visible:ring-ring/30 h-10 w-full rounded-xl border px-3 text-sm outline-none focus-visible:ring-[3px]"
            />
          )}
        </fieldset>

        {conflict && (
          <div role="alert" className="bg-muted space-y-2 rounded-xl border px-4 py-3 text-sm">
            <p className="text-pretty">{conflict}</p>
            <p className="text-muted-foreground text-pretty">
              If one person was split into two voices, say so and both will carry the name.
            </p>
            <Button
              variant="outline"
              size="sm"
              disabled={saving || !chosen}
              onClick={() => chosen && onSave(chosen, true)}
            >
              It&rsquo;s the same person
            </Button>
          </div>
        )}

        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={saving}>
            Cancel
          </Button>
          <Button disabled={!canSave || saving} onClick={save} className="rounded-full">
            {saving && <Loader2 className="animate-spin" aria-hidden />}
            {pick === 'unsure' ? 'Skip' : 'Save'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
