# Raven web

React UI for Raven: ask a question about the ingested episodes, read the answer with its citations,
and jump to the exact moment in the video. See `../docs/plans/phase-3-frontend.md` and `../docs/api.md`.

## Run

```sh
cd web
pnpm i
pnpm dev            # http://localhost:5173, mock API (VITE_MOCK=1, see .env)
```

`web/package.json` pins `packageManager` to pnpm 10.33.0 (a `~/package.json` elsewhere on the machine
forces yarn otherwise; Corepack downloads the pinned version).

- **Mock mode** (default): MSW serves `src/mocks/fixtures/*` (copied from `docs/api-examples/`) and a
  fake SSE stream with delays. A question containing "cibil", "credit" or "score" gets the answered
  fixture; anything else abstains; a question containing "fail" ends in a stream error. Add-a-video is
  simulated too (a ~20 s run; it survives reloads in the tab): a link with "offline" stays queued
  with the home machine offline, "reject" ends rejected, "limit" hits the daily limit, a Shorts
  link gets a 400, and a video already in the library opens its episode.
- **Real API**: `VITE_MOCK=0 pnpm dev` with the backend on `VITE_API_URL` (default
  `http://localhost:8000`; see `../docs/api.md` for `uvicorn`, `RAVEN_FAKE_AGENT=1`).

## Scripts

| Command                                    | What                                                             |
| ------------------------------------------ | ---------------------------------------------------------------- |
| `pnpm dev` / `pnpm build` / `pnpm preview` | Vite                                                             |
| `pnpm lint`                                | ESLint + Prettier check                                          |
| `pnpm format`                              | Prettier write                                                   |
| `pnpm test`                                | Vitest + Testing Library (MSW in Node)                           |
| `pnpm test:e2e`                            | Playwright smoke test; also writes screenshots to `screenshots/` |

## Layout

- `src/api`: contract types, fetch client, SSE parser.
- `src/mocks`: MSW handlers, fixtures.
- `src/hooks`: `useAsk` (stream reducer), `useVideos`, `useJobs` (`useAddVideo`, `useJobs`, `useJob`:
  the job's event stream, reopened when it ends, with a polling fallback).
- `src/components`: UI; `src/components/ui` is shadcn/ui (generated, not hand-edited).
- `src/pages`: Home (`/`), Ask (`/ask?q=...&v=<videoId>`), Episode (`/episodes/:videoId`, with the brief),
  Job (`/jobs/:jobId`, live progress of an added video),
  Admin (`/admin`, typed by hand, no link): the token is checked against `GET /admin/check`, kept in
  `localStorage` (`raven-admin-token`) and sent as `X-Admin-Token` on `/admin/...` calls only. In
  admin mode an episode with `unnamed_voices` shows "Who is this?" (the speaker check, one voice at
  a time), and a finished job links to it. An episode with `unconfirmed_voices` shows "Confirm names"
  (the names the pipeline applied, each Confirm or Wrong). `/admin/review` lists those across all
  episodes, plus the episodes with voices still to name. Mock mode: the token is `letmein`.
  `/dev/speaker-check` (dev only): the modal with fixture data.
- Theme tokens live in `src/index.css` (light/dark; one accent, the `--primary` indigo).
