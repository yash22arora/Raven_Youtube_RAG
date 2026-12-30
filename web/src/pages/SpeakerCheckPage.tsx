import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { SpeakerCheckModal, type SpeakerCheckChoice } from '@/components/SpeakerCheckModal'

/** Dev-only route: there is no endpoint for saving a speaker check yet. */
export function SpeakerCheckPage() {
  const [open, setOpen] = useState(true)
  return (
    <div className="mx-auto max-w-xl space-y-4 py-10 text-center">
      <h1 className="font-serif text-3xl">Speaker check (dev)</h1>
      <p className="text-muted-foreground text-sm">
        UI only. Saving does nothing yet: the API has no endpoint for confirming a name.
      </p>
      <Button onClick={() => setOpen(true)} className="rounded-full">
        Open the modal
      </Button>
      <SpeakerCheckModal
        open={open}
        onOpenChange={setOpen}
        videoId="YRCwfsryyLg"
        videoTitle="How Credit Scores Shape Your Financial Future | Bhavesh Jain | FO606 Raj Shamani"
        clip={{ start: 903, end: 912 }}
        proposedName="Bhavesh Jain"
        otherPeople={['Raj Shamani']}
        onSave={(c: SpeakerCheckChoice) => {
          toast.info(`Dev only, not saved: ${JSON.stringify(c)}`)
          setOpen(false)
        }}
      />
    </div>
  )
}
