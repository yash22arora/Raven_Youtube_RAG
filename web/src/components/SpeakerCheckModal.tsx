import { useId, useState } from 'react'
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

export type SpeakerCheckChoice =
  { kind: 'name'; name: string } | { kind: 'other'; name: string } | { kind: 'unsure' }

interface Props {
  open: boolean
  onOpenChange: (o: boolean) => void
  videoId: string
  videoTitle: string
  /** A 5-10 s clip where only this voice speaks. */
  clip: { start: number; end: number }
  proposedName: string | null
  otherPeople: string[]
  onSave: (c: SpeakerCheckChoice) => void
}

type Pick = 'proposed' | `person:${string}` | 'other' | 'unsure'

export function SpeakerCheckModal({
  open,
  onOpenChange,
  videoId,
  videoTitle,
  clip,
  proposedName,
  otherPeople,
  onSave,
}: Props) {
  const [pick, setPick] = useState<Pick | null>(null)
  const [other, setOther] = useState('')
  const group = useId()

  const canSave = pick !== null && (pick !== 'other' || other.trim().length > 0)
  const save = () => {
    if (!pick) return
    if (pick === 'proposed' && proposedName) onSave({ kind: 'name', name: proposedName })
    else if (pick.startsWith('person:')) onSave({ kind: 'name', name: pick.slice(7) })
    else if (pick === 'other') onSave({ kind: 'other', name: other.trim() })
    else onSave({ kind: 'unsure' })
  }

  const options: { value: Pick; label: string; name?: string; hint?: string }[] = [
    ...(proposedName
      ? [
          {
            value: 'proposed' as Pick,
            label: proposedName,
            name: proposedName,
            hint: 'Proposed name',
          },
        ]
      : []),
    ...otherPeople.map((p) => ({
      value: `person:${p}` as Pick,
      label: p,
      name: p,
      hint: 'Also in this episode',
    })),
    { value: 'other', label: 'Someone else' },
    { value: 'unsure', label: 'Not sure', hint: 'Keeps the voice unknown' },
  ]

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg gap-5">
        <DialogHeader>
          <DialogTitle className="font-serif text-2xl font-medium">Who is this?</DialogTitle>
          <DialogDescription>
            Listen to the clip, then tell us who is speaking. Your answer fixes every chunk of this
            voice in this episode.
          </DialogDescription>
        </DialogHeader>

        <div className="bg-muted aspect-video overflow-hidden rounded-xl border">
          <iframe
            title={`Clip from ${videoTitle}`}
            src={`https://www.youtube-nocookie.com/embed/${videoId}?start=${Math.floor(clip.start)}&end=${Math.ceil(clip.end)}&rel=0&modestbranding=1`}
            className="size-full"
            allow="encrypted-media; picture-in-picture; fullscreen"
            referrerPolicy="strict-origin-when-cross-origin"
            loading="lazy"
          />
        </div>

        <fieldset className="space-y-2">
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
              <span className="flex-1 text-sm font-medium">{o.label}</span>
              {o.hint && <span className="text-muted-foreground text-xs">{o.hint}</span>}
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

        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={!canSave} onClick={save} className="rounded-full">
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
