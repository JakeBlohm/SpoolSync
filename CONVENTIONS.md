# Coding conventions (web)

- Follow the stack chosen in SPEC.md exactly. Default if SPEC doesn't say: plain HTML, CSS
  and vanilla JavaScript in `site/`, no build step, no frameworks.
- If there is a backend, `serve.sh` starts the whole app on http://127.0.0.1:8000 and
  keeps running in the foreground. Static-only sites need no serve.sh.
- No external CDNs or network calls at runtime unless SPEC.md says so; the test browser may
  run offline. No API keys or secrets in the repo - read them from environment variables.
- Mobile-first, responsive layout: everything must work at 390px wide and 1280px wide.
  Use CSS custom properties for colours and spacing. Semantic HTML, labels on inputs.
- The browser check fails on ANY JavaScript console error or failed request - keep the
  console clean.
- Tests: logic in plain JS modules or Python functions so it can be unit tested
  (`npm test` or `tests/*.py` with pytest). Never delete or weaken tests.
- `ocd/` belongs to the build system - never edit it. Never edit `check.sh`.

# Helper tools (you may improve your own workflow)
- You MAY create helper scripts in `tools/` that make your job easier: validators, scene
  inspectors, code generators, test helpers. Document each one in `tools/README.md`
  (what it does, how to run it). Your manager reviews them.
- Tools must be safe: only read/write inside this project, no network access, no deleting
  files outside `tools/`.
- Read `LESSONS.md` before every task - it lists mistakes already made on this project.
  The shared lessons from earlier projects (general.md + the engine file) are also in
  your context - follow them too.

# Files you must NOT edit (changes are automatically reverted)
`check.sh`, `CONVENTIONS.md`, `SPEC.md`, `CLAUDE.md`, `LESSONS.md`, `IDEA.md`,
`.agent/milestones.json`, and you must not delete anything in `tests/`.
If one of these seems wrong, set status "blocked" and explain why in "problem".

# Reporting
At the end of EVERY task, overwrite `.agent/status.json` with exactly this shape:
{"status": "done" | "stuck" | "blocked", "milestone": <id>, "summary": "<what you did>",
 "problem": "<what is wrong, if not done>", "tried": ["<things you tried>"]}
- "done"    = every acceptance criterion is met AND ./check.sh passes.
- "stuck"   = you tried and cannot make it work.
- "blocked" = you need a decision the spec doesn't answer.
Be honest. Saying "stuck" early gets you help; falsely saying "done" wastes the night.
