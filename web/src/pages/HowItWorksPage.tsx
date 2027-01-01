import { ArrowLeft, ArrowRight, Ban, Check, Minus } from 'lucide-react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { useState } from 'react'
import { Dither, type DitherShape } from '@/components/Dither'
import { cn } from '@/lib/utils'

type Where = 'home' | 'cloud'

interface Stage {
  id: string
  title: string
  body: string
  /** Where YouTube itself is the obstacle. */
  blockedInCloud?: boolean
}

// The pipeline a new video goes through (docs/ARCHITECTURE.md), in plain words.
const STAGES: Stage[] = [
  {
    id: 'find',
    title: 'Find the video',
    body: 'Raven lists a channel’s uploads through YouTube’s official API, with a key. That works from anywhere.',
  },
  {
    id: 'captions',
    title: 'Fetch the captions',
    body: 'The transcript comes from the video’s watch page. YouTube answers cloud servers with a bot check or an outright block, so this only works from a home connection.',
    blockedInCloud: true,
  },
  {
    id: 'audio',
    title: 'Fetch the audio',
    body: 'Telling people apart needs the sound, not just the words. Downloading it is refused from data-centre addresses too.',
    blockedInCloud: true,
  },
  {
    id: 'voices',
    title: 'Tell the voices apart',
    body: 'A speaker-diarization model splits the audio into who spoke when. It runs on the laptop, and the audio stays there.',
  },
  {
    id: 'names',
    title: 'Name the voices',
    body: 'Names come from the title, the description, what people say to each other and voices Raven has heard before. When it can’t tell, the voice stays “unknown”. A name it is fairly sure of shows as “probable” until a person confirms it.',
  },
  {
    id: 'chunks',
    title: 'Cut into moments',
    body: 'The transcript is cut where the speaker changes, so a question stays with its answer. Each moment is embedded so it can be searched.',
  },
  {
    id: 'brief',
    title: 'Write the brief',
    body: 'A short summary and a few questions worth asking, each with a quote from the episode.',
  },
]

const ASK_SHAPES: DitherShape[] = ['simplex', 'swirl', 'wave', 'warp', 'ripple']

const ASK_STEPS = [
  [
    'Understand',
    'The question is turned into searches, and a speaker filter when you name someone.',
  ],
  ['Search', 'Keyword and meaning-based search find candidate moments across every episode.'],
  ['Read', 'The agent reads the surrounding conversation, with each line tagged by who said it.'],
  ['Draft', 'It writes an answer as short claims, each pointing at a moment.'],
  [
    'Check',
    'Every quote is matched word for word against the transcript, and the speaker credited has to be the one who said it. Claims that fail are repaired or dropped.',
  ],
] as const

function Status({ where, stage, index }: { where: Where; stage: Stage; index: number }) {
  const firstBlocked = STAGES.findIndex((s) => s.blockedInCloud)
  if (where === 'home' || (!stage.blockedInCloud && index < firstBlocked)) {
    return (
      <span className="text-primary inline-flex items-center gap-1 text-xs font-medium">
        <Check className="size-3.5" aria-hidden /> Works
      </span>
    )
  }
  if (stage.blockedInCloud) {
    return (
      <span className="text-destructive inline-flex items-center gap-1 text-xs font-medium">
        <Ban className="size-3.5" aria-hidden /> Blocked by YouTube
      </span>
    )
  }
  return (
    <span className="text-muted-foreground inline-flex items-center gap-1 text-xs">
      <Minus className="size-3.5" aria-hidden /> Never starts
    </span>
  )
}

function WhereToggle({ where, onChange }: { where: Where; onChange: (w: Where) => void }) {
  const options: { value: Where; label: string }[] = [
    { value: 'home', label: 'Home laptop' },
    { value: 'cloud', label: 'Cloud server' },
  ]
  return (
    <div
      role="group"
      aria-label="Where the pipeline runs"
      className="bg-secondary inline-flex rounded-full p-1"
    >
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={where === o.value}
          onClick={() => onChange(o.value)}
          className={cn(
            'focus-visible:ring-ring rounded-full px-4 py-1.5 text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none',
            where === o.value
              ? 'bg-card text-foreground font-medium shadow-sm'
              : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

/** The wall: a band of dithering that shows up where YouTube turns cloud servers away. */
function Wall({ where }: { where: Where }) {
  const reduce = useReducedMotion()
  const closed = where === 'cloud'
  return (
    <motion.div
      aria-hidden
      initial={false}
      animate={{ height: closed ? 72 : 10, opacity: closed ? 1 : 0.35 }}
      transition={reduce ? { duration: 0 } : { duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
      className="relative my-1 overflow-hidden rounded-lg border"
    >
      <Dither
        shape={closed ? 'warp' : 'simplex'}
        size={closed ? 4 : 2}
        speed={0.7}
        className="absolute inset-0"
      />
    </motion.div>
  )
}

const ROW = '2.75rem' // height of one step in the list; the line maths below depends on it

/** The ask pipeline as a flow: pick a step on the left, read only that step on the right. */
function AskFlow() {
  const reduce = useReducedMotion()
  const [at, setAt] = useState(0)
  const step = ASK_STEPS[at]
  const last = ASK_STEPS.length - 1
  const grow = reduce ? { duration: 0 } : { duration: 0.35, ease: 'easeOut' as const }
  return (
    <div className="grid gap-x-8 gap-y-5 sm:grid-cols-[10rem_minmax(0,1fr)]">
      <ol className="relative flex sm:block" aria-label="Steps of an answer">
        {/* Phone: the steps lie in a row. Solid up to the chosen step, dotted on to the last. */}
        <motion.span
          aria-hidden
          className="bg-primary absolute h-0.5 -translate-y-1/2 sm:hidden"
          style={{ left: '10%', top: '2.875rem' }}
          initial={false}
          animate={{ width: `${20 * at}%` }}
          transition={grow}
        />
        <motion.span
          aria-hidden
          className="border-muted-foreground/50 absolute h-0 -translate-y-1/2 border-t-2 border-dotted sm:hidden"
          style={{ top: '2.875rem' }}
          initial={false}
          animate={{ left: `${10 + 20 * at}%`, width: `${20 * (last - at)}%` }}
          transition={grow}
        />
        {/* Wider screens: solid down to the chosen step, dotted from there to the last one. */}
        <motion.span
          aria-hidden
          className="bg-primary absolute left-[1.1rem] hidden w-0.5 -translate-x-1/2 sm:block"
          style={{ top: `calc(${ROW} / 2)` }}
          initial={false}
          animate={{ height: `calc(${ROW} * ${at})` }}
          transition={grow}
        />
        <motion.span
          aria-hidden
          className="border-muted-foreground/50 absolute left-[1.1rem] hidden w-0 -translate-x-1/2 border-l-2 border-dotted sm:block"
          initial={false}
          animate={{
            top: `calc(${ROW} * ${at} + ${ROW} / 2)`,
            height: `calc(${ROW} * ${last - at})`,
          }}
          transition={grow}
        />
        {ASK_STEPS.map(([name], i) => (
          <li key={name} className="relative z-10 flex-1 sm:h-11 sm:flex-none">
            <button
              type="button"
              aria-pressed={i === at}
              onClick={() => setAt(i)}
              className="focus-visible:ring-ring group flex h-full w-full flex-col-reverse items-center gap-2 rounded-xl text-left focus-visible:ring-[3px] focus-visible:outline-none sm:flex-row sm:gap-3 sm:rounded-full"
            >
              <span
                aria-hidden
                className="flex h-9 w-9 shrink-0 items-center justify-center sm:h-auto"
              >
                {i === at ? (
                  <span className="bg-primary text-primary-foreground flex size-9 items-center justify-center rounded-full text-sm font-medium tabular-nums">
                    {i + 1}
                  </span>
                ) : (
                  <span
                    className={cn(
                      'size-3 rounded-full border-2 transition-colors',
                      i < at
                        ? 'border-primary bg-primary'
                        : 'border-muted-foreground/60 bg-background group-hover:border-primary',
                    )}
                  />
                )}
              </span>
              <span
                className={cn(
                  'h-5 text-center text-xs transition-colors sm:h-auto sm:text-left sm:text-sm',
                  i === at ? 'text-foreground font-medium' : 'text-muted-foreground',
                )}
              >
                {name}
              </span>
            </button>
          </li>
        ))}
      </ol>

      {/* The card is as tall as the list, so nothing is left empty beside it. */}
      <div className="bg-secondary relative isolate flex min-h-[calc(2.75rem*5)] flex-col justify-between gap-5 overflow-hidden rounded-xl px-5 py-4">
        <Dither
          key={at}
          shape={ASK_SHAPES[at]}
          size={4}
          speed={0.4}
          className="absolute inset-y-0 right-0 -z-10 hidden w-3/5 [mask-image:linear-gradient(to_right,transparent,rgb(0_0_0/0.1)_20%,rgb(0_0_0/0.35)_45%,rgb(0_0_0/0.7)_72%,black)] opacity-40 sm:block"
        />
        {/* Phone: the dither sits in the bottom-right corner and fades out on its open sides. */}
        <Dither
          key={`m${at}`}
          shape={ASK_SHAPES[at]}
          size={4}
          speed={0.4}
          className="absolute right-0 bottom-0 -z-10 h-3/5 w-4/5 [mask-image:radial-gradient(farthest-side_at_100%_100%,black,rgb(0_0_0/0.75)_20%,rgb(0_0_0/0.45)_42%,rgb(0_0_0/0.2)_65%,rgb(0_0_0/0.06)_85%,transparent)] opacity-40 sm:hidden"
        />
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={at}
            role="status"
            aria-live="polite"
            initial={reduce ? false : { opacity: 0, x: 8 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="max-w-md space-y-1.5"
          >
            <p className="text-muted-foreground text-xs tabular-nums">
              Step {at + 1} of {ASK_STEPS.length}
            </p>
            <h3 className="font-serif text-xl font-medium">{step[0]}</h3>
            <p className="text-secondary-foreground text-pretty">{step[1]}</p>
          </motion.div>
        </AnimatePresence>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setAt(at - 1)}
            disabled={at === 0}
            className="bg-background hover:bg-accent focus-visible:ring-ring inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none disabled:pointer-events-none disabled:opacity-40"
          >
            <ArrowLeft className="size-3.5" aria-hidden /> Back
          </button>
          <button
            type="button"
            onClick={() => setAt(at + 1)}
            disabled={at === last}
            className="bg-background hover:bg-accent focus-visible:ring-ring inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none disabled:pointer-events-none disabled:opacity-40"
          >
            Next <ArrowRight className="size-3.5" aria-hidden />
          </button>
        </div>
      </div>
    </div>
  )
}

export function HowItWorksPage() {
  const reduce = useReducedMotion()
  const [where, setWhere] = useState<Where>('home')
  const wallAt = STAGES.findIndex((s) => s.blockedInCloud)

  return (
    <div className="mx-auto max-w-3xl space-y-20">
      <motion.header
        initial={reduce ? false : { opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, ease: 'easeOut' }}
        className="space-y-5 pt-2 sm:pt-8"
      >
        <h1 className="font-serif text-4xl leading-[1.1] font-medium tracking-tight text-balance sm:text-5xl">
          Questions can run anywhere. Getting a video in has to happen at home.
        </h1>
        <p className="text-muted-foreground max-w-xl text-lg text-pretty">
          Raven turns a podcast into something you can ask questions of, and shows exactly where
          each answer came from. Reading that corpus is cheap and runs on any server. Putting a new
          video into it is the part YouTube makes hard.
        </p>
      </motion.header>

      <section aria-labelledby="journey-h" className="space-y-6">
        <div className="space-y-2">
          <h2 id="journey-h" className="font-serif text-2xl font-medium">
            What happens to a new video
          </h2>
          <p className="text-muted-foreground max-w-xl text-pretty">
            Switch where the pipeline runs and watch where it stops.
          </p>
        </div>
        <WhereToggle where={where} onChange={setWhere} />

        <ol className="space-y-0">
          {STAGES.map((stage, i) => (
            <li key={stage.id}>
              {i === wallAt && <Wall where={where} />}
              <div
                className={cn(
                  'border-border relative grid gap-x-6 gap-y-1 border-l py-4 pl-6 transition-opacity sm:grid-cols-[minmax(0,1fr)_9.5rem]',
                  where === 'cloud' && i > wallAt - 1 && !stage.blockedInCloud && 'opacity-45',
                )}
              >
                <span
                  aria-hidden
                  className={cn(
                    'bg-background absolute top-[1.45rem] -left-[5px] size-2.5 rounded-full border-2 transition-colors',
                    where === 'cloud' && stage.blockedInCloud
                      ? 'border-destructive'
                      : 'border-primary',
                  )}
                />
                <div className="space-y-1">
                  <h3 className="font-medium">{stage.title}</h3>
                  <p className="text-muted-foreground max-w-lg text-sm text-pretty">{stage.body}</p>
                </div>
                <div className="sm:pt-0.5 sm:text-right" aria-live="polite">
                  <Status where={where} stage={stage} index={i} />
                </div>
              </div>
            </li>
          ))}
        </ol>

        <AnimatePresence mode="wait" initial={false}>
          <motion.p
            key={where}
            initial={reduce ? false : { opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="bg-secondary text-secondary-foreground max-w-xl rounded-xl px-4 py-3 text-sm text-pretty"
          >
            {where === 'home'
              ? 'From a home connection every step goes through. The whole pipeline runs on the laptop and writes straight to the database.'
              : 'From a cloud server the run stops at the captions. Nothing after that can start, because there is nothing to work on.'}
          </motion.p>
        </AnimatePresence>
      </section>

      <section aria-labelledby="queue-h" className="space-y-6">
        <div className="space-y-2">
          <h2 id="queue-h" className="font-serif text-2xl font-medium">
            So a new video waits for the laptop
          </h2>
          <p className="text-muted-foreground max-w-xl text-pretty">
            Adding a video from the page won’t run anything on the server. It queues a job, and the
            home machine picks it up when it’s awake.
          </p>
        </div>
        <ol className="grid gap-4 sm:grid-cols-3">
          {[
            [
              'You paste a link',
              'The server checks it is a public YouTube video and adds a row to a queue. No video is touched yet.',
            ],
            [
              'The laptop asks',
              'It checks the queue every 15 seconds while busy and every 2 minutes when idle. It only ever calls out; nothing on it is reachable from the internet.',
            ],
            [
              'The video goes live',
              'When the last stage finishes, the episode is searchable. The page shows progress, and whether the laptop is online.',
            ],
          ].map(([title, body]) => (
            <li key={title} className="space-y-1.5 border-t pt-4">
              <h3 className="font-medium">{title}</h3>
              <p className="text-muted-foreground text-sm text-pretty">{body}</p>
            </li>
          ))}
        </ol>
        <p className="text-muted-foreground max-w-xl text-sm text-pretty">
          A job carries a video id and nothing else. The laptop builds the YouTube address itself
          and never runs anything the queue tells it to.
        </p>
      </section>

      <section aria-labelledby="ask-h" className="space-y-6">
        <div className="space-y-2">
          <h2 id="ask-h" className="font-serif text-2xl font-medium">
            What happens when you ask
          </h2>
          <p className="text-muted-foreground max-w-xl text-pretty">
            These are the steps you see while an answer is on its way. None of them talk to YouTube.
            Pick a step to read what it does.
          </p>
        </div>
        <AskFlow />
      </section>
    </div>
  )
}
