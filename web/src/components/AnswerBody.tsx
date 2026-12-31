import { motion, useReducedMotion } from 'motion/react'
import { useMemo } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import type { Citation } from '@/api/types'
import { splitSentences } from '@/lib/sentences'
import { CitationChip } from '@/components/CitationChip'

interface Props {
  answer: string
  citations: Citation[]
  onSelect: (c: Citation) => void
}

const BLOCK_START = /^\s*(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|>)/

export function AnswerBody({ answer, citations, onSelect }: Props) {
  const reduce = useReducedMotion()
  const byId = useMemo(() => new Map(citations.map((c) => [c.id, c])), [citations])

  const components: Components = useMemo(
    () => ({
      p: ({ children }) => <>{children}</>,
      a: ({ href, children }) => {
        const m = /^#cite-(\d+)$/.exec(href ?? '')
        if (m)
          return (
            <CitationChip n={Number(m[1])} citation={byId.get(Number(m[1]))} onSelect={onSelect} />
          )
        return (
          <a
            href={href}
            target="_blank"
            rel="noreferrer"
            className="text-primary underline underline-offset-2"
          >
            {children}
          </a>
        )
      },
    }),
    [byId, onSelect],
  )

  const md = (s: string) => (
    <ReactMarkdown components={components}>
      {s.replace(/\[(\d+)\]/g, '[$1](#cite-$1)')}
    </ReactMarkdown>
  )

  const paragraphs = answer.split(/\n{2,}/).filter((p) => p.trim())
  let sentenceIndex = 0

  return (
    <div
      data-testid="answer"
      className="space-y-5 font-serif text-[1.1875rem] leading-[1.75] text-pretty sm:text-[1.25rem]"
    >
      {paragraphs.map((p, pi) => {
        if (BLOCK_START.test(p)) {
          return (
            <motion.div
              key={pi}
              initial={reduce ? false : { opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              className="[&_li]:my-1 [&_ol]:list-decimal [&_ol]:pl-6 [&_ul]:list-disc [&_ul]:pl-6"
            >
              <ReactMarkdown components={{ ...components, p: ({ children }) => <p>{children}</p> }}>
                {p.replace(/\[(\d+)\]/g, '[$1](#cite-$1)')}
              </ReactMarkdown>
            </motion.div>
          )
        }
        return (
          <p key={pi}>
            {splitSentences(p).map((s, si) => {
              const delay = reduce ? 0 : Math.min(sentenceIndex++, 12) * 0.14
              return (
                <motion.span
                  key={si}
                  initial={reduce ? false : { opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ duration: 0.45, delay, ease: 'easeOut' }}
                >
                  {md(s)}{' '}
                </motion.span>
              )
            })}
          </p>
        )
      })}
    </div>
  )
}
