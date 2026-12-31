# Raven skills

Step-by-step runbooks for the repeatable parts of Raven, so any agent (or person) can run the
whole process without re-deriving it. Each skill is a folder:

```
<skill>/
  SKILL.md       when to use it, the steps in order, what good output looks like, what to do when it fails
  scripts/       shell wrappers for the commands (run from anywhere inside the repo)
  references/    longer material: option tables, rules, formats, troubleshooting
```

| Skill | Use it to |
|---|---|
| `raven-setup` | set up or check a machine: Postgres, deps, keys, migrations, ffmpeg/deno, Hugging Face |
| `raven-ingest` | add channels, discover videos, fetch captions + chapters, chunk, check stats |
| `raven-speakers` | download audio, diarize with pyannote, name speakers from a human reference, score diarization |
| `raven-chunk-benchmark` | run the chunking benchmark, audit the golden set, log an experiment |
| `raven-retrieval` | search, `raven ask`, traces, the retrieval and answer benchmarks, the API (Phase 3) |
| `raven-db-queries` | look things up in the database (video ids, statuses, coverage) |
| `raven-dev-workflow` | tests, lint, migrations, the phase loop, commits, keeping these skills current |

Claude Code looks for project skills in `.claude/skills/`; link it once:
`mkdir -p .claude && ln -s ../skills .claude/skills`. Other agents read `skills/` directly.

**Keep them current.** When a command, option, default, table or step changes, update the
matching skill in the same change (see `raven-dev-workflow`). A stale runbook is worse than none.
