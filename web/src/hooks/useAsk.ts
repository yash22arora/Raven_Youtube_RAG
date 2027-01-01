import { useEffect, useReducer } from 'react'
import { ApiError, askStream } from '@/api/client'
import type { AskResponse, Citation, StreamEvent, StreamStage } from '@/api/types'

export interface AskState {
  phase: 'idle' | 'streaming' | 'done' | 'error'
  stage: StreamStage | null
  answer: string
  citations: Citation[]
  result: AskResponse | null
  error: string | null
  /** Set when the server said "not now" (429 / 503): the UI shows it as a limit, not a failure. */
  limit: { status: number; retryAt: string | null } | null
}

export const initialAsk: AskState = {
  phase: 'idle',
  stage: null,
  answer: '',
  citations: [],
  result: null,
  error: null,
  limit: null,
}

export type AskAction =
  StreamEvent | { event: 'start' } | { event: 'fail'; message: string; limit?: AskState['limit'] }

export function askReducer(state: AskState, a: AskAction): AskState {
  switch (a.event) {
    case 'start':
      return { ...initialAsk, phase: 'streaming' }
    case 'status':
      return { ...state, stage: a.data.stage }
    case 'answer':
      return { ...state, answer: state.answer + a.data.delta }
    case 'citation':
      return state.citations.some((c) => c.id === a.data.id)
        ? state
        : { ...state, citations: [...state.citations, a.data] }
    case 'done':
      return {
        ...state,
        phase: 'done',
        stage: 'done',
        answer: a.data.answer,
        citations: a.data.citations,
        result: a.data,
      }
    case 'error':
      return { ...state, phase: 'error', error: a.data.message }
    case 'fail':
      return state.phase === 'streaming'
        ? { ...state, phase: 'error', error: a.message, limit: a.limit ?? null }
        : state
  }
}

/** Streams an answer for (question, videoIds). Restarts when they change. */
export function useAsk(question: string | null, videoIds: string[], speaker?: string, attempt = 0) {
  const [state, dispatch] = useReducer(askReducer, initialAsk)
  const key = videoIds.join(',')

  useEffect(() => {
    if (!question) return
    const ctl = new AbortController()
    dispatch({ event: 'start' })
    // Start on the next tick so React StrictMode's throwaway first effect never hits the API
    // (every real question costs money, and the server keeps running an aborted request).
    const timer = setTimeout(() => {
      void run()
    }, 0)
    const run = () =>
      askStream(
        { question, video_ids: key ? key.split(',') : undefined, speaker },
        dispatch,
        ctl.signal,
      )
        .then(() => {
          // The stream ended without `done` or `error`.
          if (!ctl.signal.aborted)
            dispatch({
              event: 'fail',
              message: 'The connection closed before the answer finished.',
            })
        })
        .catch((e: unknown) => {
          if (!ctl.signal.aborted)
            dispatch({
              event: 'fail',
              message: e instanceof Error ? e.message : 'Something went wrong.',
              limit:
                e instanceof ApiError && e.isLimit
                  ? { status: e.status, retryAt: e.retryAt }
                  : undefined,
            })
        })
    return () => {
      clearTimeout(timer)
      ctl.abort()
    }
  }, [question, key, speaker, attempt])

  return state
}
