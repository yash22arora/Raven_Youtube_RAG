import { useState } from 'react'
import { toast } from 'sonner'
import type { VoicesView } from '@/api/types'
import { SpeakerCheckModal } from '@/components/SpeakerCheckModal'
import { Button } from '@/components/ui/button'
import voices from '@/mocks/fixtures/voices.json'

const view = voices as unknown as VoicesView

/** Dev-only preview of the modal with fixture data. The real flow lives on the episode page. */
export function SpeakerCheckPage() {
  const [open, setOpen] = useState(true)
  return (
    <div className="mx-auto max-w-xl space-y-4 py-10 text-center">
      <h1 className="font-serif text-3xl">Speaker check (dev)</h1>
      <p className="text-muted-foreground text-sm">
        A preview with fixture data. Saving does nothing here.
      </p>
      <Button onClick={() => setOpen(true)} className="rounded-full">
        Open the modal
      </Button>
      <SpeakerCheckModal
        open={open}
        onOpenChange={setOpen}
        videoId={view.video_id}
        videoTitle={view.title}
        voice={view.voices[0]}
        people={view.people}
        named={view.named}
        position={{ index: 1, total: view.voices.length }}
        onSave={(name) => {
          toast.info(`Dev only, not saved: ${name}`)
          setOpen(false)
        }}
        onSkip={() => setOpen(false)}
      />
    </div>
  )
}
