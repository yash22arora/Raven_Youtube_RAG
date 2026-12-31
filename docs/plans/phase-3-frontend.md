# Phase 3 frontend plan: agent B (React UI)

Written 30 Dec 2026 by Claude (Opus) with Yash, for a Claude Code CLI agent working unattended
overnight, in parallel with agent A (backend, `docs/plans/phase-3-overnight.md`). **Goal for the
morning:** a polished, working React app in `web/` that Yash can open, click through with mock
data, and point at the real API once agent A's agent is live.

Yash cares a lot about how this looks. Treat visual quality as a requirement, not a finish.

## Ground rules

1. **Wait for the contract.** Start only when `docs/api.md` begins with `API CONTRACT READY`
   (agent A writes it first, about an hour in). Until then: read this plan, `docs/PLAN.md`
   ("Phase 3 plan", "UI notes", "Attribution principles"), and scaffold the app (step 1) with no
   API code.
2. **Stay in `web/`.** Don't edit anything outside it except the "Progress" section at the end
   of this file. Agent A owns the backend, `docs/api.md` and `docs/NEXT.md`. If the contract
   blocks you, write the problem under "Contract questions" here; don't change the API yourself.
3. **Commits: none.** No commit, push or branch switch. Yash commits in the morning.
4. **No network calls to OpenAI or YouTube from tests.** The YouTube player loads in the browser
   only.
5. Run the backend only through its documented commands (`docs/api.md`), and only after step 8
   of agent A's plan; until then use mock mode.

## Stack (decided)

| Layer | Pick |
|---|---|
| App | Vite + React + TypeScript (strict), pnpm, in `web/` |
| Styling | Tailwind CSS |
| Components | shadcn/ui (Radix underneath): Dialog, Tooltip, Popover, Tabs, Badge, Skeleton, Sonner toasts |
| Motion | Motion (`motion/react`, formerly Framer Motion) |
| Data | TanStack Query; types generated from the API's OpenAPI schema (`openapi-typescript`) or hand-written from `docs/api.md` + `docs/api-examples/` |
| Streaming | `fetch` + a small SSE reader for `GET /ask/stream` (handle `status`, `answer`, `citation`, `done`, `error`) |
| Player | YouTube IFrame API (`react-youtube` or a thin wrapper): seek to a citation's `start` on click |
| Mocks | MSW (Mock Service Worker) serving `docs/api-examples/*.json`, plus a fake SSE stream; on by default with `VITE_MOCK=1` |
| Tests | Vitest + Testing Library for components; one Playwright smoke test that also saves screenshots |

Add other libraries only if they earn it, and list each one with its reason in "Progress".
Avoid component collections built around flashy effects (Aceternity, Magic UI); at most one
subtle effect on the empty state.

## Design direction

- **Calm, editorial, content-first.** The answer and its sources are the product. Think a good
  reading app, not a dashboard.
- Light and dark themes (system default, toggle in the header). One accent colour; neutrals do the
  rest. No gradient backgrounds. Generous whitespace, a clear type scale (one sans for UI, e.g.
  Inter or Geist; tabular numbers for timestamps), 8 px spacing grid, soft radii, subtle borders
  over heavy shadows.
- Motion is functional: the answer fades in by sentence, citation cards expand smoothly, the player
  panel slides in. Respect `prefers-reduced-motion`.
- Accessible: keyboard navigation everywhere, visible focus, WCAG AA contrast in both themes,
  labelled controls, the stream announced politely to screen readers.
- Responsive: desktop first (answer left, player and sources right), works on a phone (player on
  top, sources as a sheet).

## Screens and components

1. **Home / ask.** A large question box ("Ask anything about these episodes"), example questions
   as chips, and the episode library below: cards with thumbnail, title, channel, date, duration
   and the speakers' faces as initials avatars. Filter by channel; search titles.
2. **Answer view.**
   - The question on top; a status line driven by `status` events ("Searching episodes…",
     "Reading the conversation…", "Checking citations…") with a quiet progress shimmer.
   - The answer, rendered from markdown, with inline citation chips `[1]`. Hover a chip:
     a preview card. Click: scroll to the source card and seek the player.
   - **Source cards** (one per citation): speaker name with an attribution badge (verified =
     solid, probable = outlined with "probable" tooltip, unknown = grey "unknown speaker", never
     a guessed name), role (host/guest) if present, the quote in a pull-quote style when there is
     one, otherwise the excerpt with speaker-tagged lines, "▶ 08:42" button, video title and
     channel.
   - **Abstained** answers get their own calm state ("Not discussed in these episodes") with
     suggestions to rephrase.
   - A small "validation" footnote: passed / repaired / skipped, with the issues listed in a
     popover (developer-facing, collapsed by default).
   - Usage line in tiny type: model, cost, latency (useful for demos).
3. **Player panel.** Sticky YouTube embed; clicking any timestamp seeks it; shows the current
   chapter title under the video when chapters exist.
4. **Episode page** (`/episodes/:videoId`): player, chapters list (click to seek), speakers with
   roles and attribution, and an "Ask about this episode" box (sends `video_ids=[id]`).
5. **Speaker check modal** (from `docs/PLAN.md` "UI notes"): build the UI only (clip player with
   start/end, the proposed name, the episode's other people, "someone else", "not sure") behind a
   dev route; there's no endpoint yet. Note it in "Contract questions".
6. Empty, loading (skeletons) and error states for every screen; toasts for network errors.

## Steps

1. **Scaffold** (before the contract): Vite + TS + Tailwind + shadcn/ui init, theme tokens
   (light/dark), layout shell (header with logo text "Raven", theme toggle), routing
   (`/`, `/ask`, `/episodes/:videoId`), lint (ESLint + Prettier), Vitest setup, `web/README.md`.
2. **Types + mocks** (after `API CONTRACT READY`): types from the contract, MSW handlers from
   `docs/api-examples/`, a fake SSE stream that emits statuses with delays, then answer deltas,
   citations and `done`.
3. **Home + library**, then **Answer view** with streaming, chips and source cards, then the
   **player** linking, then the **episode page**, then the **speaker-check modal** (dev route).
4. **Polish pass**: spacing, type, both themes, motion, mobile layout, keyboard flow. Take
   Playwright screenshots of every screen in both themes at desktop and phone widths into
   `web/screenshots/` and look at them yourself (open the PNGs); fix what looks off, then take
   them again. Do at least two passes.
5. **Real API** (only after agent A's step 8, `docs/api.md` says how to run it): run with
   `VITE_MOCK=0` against `uvicorn` (with `RAVEN_FAKE_AGENT=1` first, then the real agent for 2-3
   questions at most; each real question costs OpenAI money, so keep it to that). Note anything that
   didn't match the contract.
6. **Tests**: components (citation chip -> card -> seek call; attribution badges per state;
   abstained state; SSE reader on a recorded stream), one Playwright smoke test in mock mode.
   `pnpm lint && pnpm test && pnpm build` must pass.

## Progress (agent B writes here)

At the end of the night, fill in: what's built, how to run it (`pnpm i`, `pnpm dev`, mock vs real
API), the libraries added and why, screenshots to look at first, known gaps, and "Contract
questions" for agent A or Yash.

### Status (agent B, 30 Dec 2026: steps 1-4 and 6 done in mock mode; step 5 waits)

- **Built:** `web/` with Vite + React 19 + TypeScript (strict), Tailwind v4, shadcn/ui (new-york, radix),
  light/dark/system theme with header toggle, routes `/`, `/ask`, `/episodes/:videoId`,
  `/dev/speaker-check`, ESLint + Prettier, Vitest + Testing Library, Playwright (chromium installed).
- **Run:** `cd web && pnpm i && pnpm dev` (mock mode by default). See `web/README.md`.
- **Packages:** pnpm 10.33.0 (pinned in `web/package.json`; Corepack's pnpm 12.6.0 download was broken),
  react-router 8, motion, @tanstack/react-query, msw 3, @playwright/test, react-markdown (answer
  markdown), sonner (toasts), lucide-react (icons), @fontsource-variable/inter and source-serif-4
  (fonts, self-hosted), TypeScript pinned to ~5.9 (typescript-eslint support).
- **Mock mode:** MSW + fixtures copied from `docs/api-examples/`, fake SSE with delays. 23 Vitest tests
  (SSE parser on the recorded stream, badges, source cards, ask page flow, abstained, error) and a
  Playwright smoke test; `pnpm lint && pnpm test && pnpm build` pass.
- **Known gaps:** the player seeks through iframe postMessage, so "current chapter" follows the last seek,
  not live playback; the contract's `answer` event is one whole text, so the sentence-by-sentence fade
  is client-side; the speaker-check modal is UI only (no endpoint); real API (step 5) not run yet.
- **Real API (step 5, done 30 Dec):** ran uvicorn (`RAVEN_FAKE_AGENT=1`, then the real agent) with
  `VITE_MOCK=0` via `pnpm exec playwright test -c playwright.real.config.ts` (`e2e/real.spec.ts`; CORS only
  allows port 5173). Library (34 episodes), stream, citations, abstained and 404 episode all matched the
  contract; no type mismatches. Real agent: 2 questions (Bhavesh/CIBIL answered in 11 s, $0.003, 2 sources;
  a pasta question hit a backend error, below). Fixed on my side: sentence splitting put the `[n]` marker
  that follows a full stop on the next sentence; the UI now starts the stream on the next tick so React
  StrictMode's throwaway effect no longer fires a duplicate paid request; long error text is shortened.
- **Screenshots:** `web/screenshots/` (answer-*, home-*, abstained-*, episode-*, speaker-check-*).

### Contract questions

- BUG for agent A: two identical `/ask/stream` requests at once (an aborted request keeps running on the server) made the second fail with `UniqueViolation` on `llm_cache_pkey` (INSERT INTO llm_cache), surfaced to the UI as an `error` event. The cache write needs `ON CONFLICT DO NOTHING`/upsert. Seen with the pasta question on the real agent.
- Speaker check needs an endpoint to save a confirmed name and one to pick a clip (voice, start, end).
- `/ask/stream` sends the whole answer in one event; true token deltas would need a contract change.
