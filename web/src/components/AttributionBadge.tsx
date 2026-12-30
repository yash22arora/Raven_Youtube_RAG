import { BadgeCheck, HelpCircle } from 'lucide-react'
import type { Attribution } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

/**
 * verified = solid, probable = outlined with a tooltip, unknown = grey.
 * An unknown speaker is never shown under a guessed name.
 */
export function AttributionBadge({ attribution }: { attribution: Attribution }) {
  if (attribution === 'verified') {
    return (
      <Badge data-attribution="verified" className="gap-1 rounded-full px-2 text-[11px]">
        <BadgeCheck className="size-3" aria-hidden />
        verified
      </Badge>
    )
  }
  if (attribution === 'probable') {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge
            data-attribution="probable"
            variant="outline"
            tabIndex={0}
            className="text-primary border-primary/50 gap-1 rounded-full px-2 text-[11px]"
          >
            <HelpCircle className="size-3" aria-hidden />
            probable
          </Badge>
        </TooltipTrigger>
        <TooltipContent>
          Named automatically from the voice and the episode details. Not yet confirmed by a person.
        </TooltipContent>
      </Tooltip>
    )
  }
  return (
    <Badge
      data-attribution="unknown"
      variant="secondary"
      className="text-muted-foreground rounded-full px-2 text-[11px]"
    >
      unknown speaker
    </Badge>
  )
}
