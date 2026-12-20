# Phase loop and working style

1. **Opus** writes interfaces + failing tests (only sensible tests: one right answer, no asserting
   on LLM prose) and marks learning-critical parts `# TODO(yash)` unless Yash asks Claude to write them.
2. **Sonnet** (cheaper model, background) builds plumbing, docs and the phase guide.
3. **Yash** implements `TODO(yash)` parts, or asks Claude to.
4. **Opus** reviews everything before it is copied to the repo, runs the full suite.
5. Yash runs real commands on his Mac (YouTube/OpenAI/Hugging Face are unreachable from the
   cloud workspace) and shares the output; Claude analyses and logs it.

## Reporting to Yash

Short, formatted replies (no long prose):

- What changed / Observations / Findings (comprehensive)
- Commit status
- Commit readiness
- Next steps for you

## Safety rules

- Don't work around YouTube blocks (no proxies, no rotating IPs). Stop, wait, smaller batches.
- Never print or log `.env` values; only check that keys are set.
