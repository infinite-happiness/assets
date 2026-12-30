# Project guidance for coding agents

## How to work with the user

- Do not make implementation decisions on the user's behalf. Explain the proposed approach and ask whether it is wanted before writing changes to disk, especially for time-consuming work.
- If a requirement is unclear, stop and ask a clarifying question before writing code.
- Do not edit `AGENTS.md` unless the user explicitly approves updating it.
- Change only what the user asked for. Point out worthwhile adjacent improvements separately and ask before including them.
- If you find dead code or bugs outside the requested change, tell the user; do not silently expand the scope to fix them.
- Before filesystem-extension work in a different folder, tell the user which folder has been in use so far. Read efficiently: prefer targeted searches and relevant ranges over dumping large files.

## Code quality

- Write clear, correct, maintainable code that follows existing project patterns. Avoid surprising or unnecessarily clever implementations.
- Add concise, relevant comments only where they clarify code behavior or intent. Comments explain the code, not steps for the user to perform.
- Preserve unrelated user changes and data. Do not silently rewrite intentional values, including placeholder icon references in `nav/sites.json`.
- Do not delete or move files as part of a requested cleanup. Instead, provide the user with the appropriate OS-specific deletion command.

## Project workflow

- Keep `run.py` as the cross-platform, no-argument entry point. Its menu uses arrow keys and Enter; don't introduce required command-line arguments or OS-specific script folders without a clear need.
- The deploy workflow validates first, checks the Git worktree, then pushes the current commit to the configured upstream. Do not create commits automatically.
- Ask before changing or assuming deployment behavior beyond the configured `git push`.
- Show warnings before the deploy pause. Require Enter to confirm deployment when warnings exist; Ctrl+C cancels.
- Put error and warning totals in the final validation summary at the bottom. Show a green summary on success.
- Preserve `Ctrl+C` cancellation behavior.
- After a successful push, show the GitHub repository and GitHub Pages URLs.

## Validation and diagnostics

- Keep the `ERRORS` and `WARNINGS` policy lists near the top of `run.py` aligned with actual validation behavior.
- Invalid JSON/schema and malformed SVGs are errors that stop deployment.
- Missing, directory-valued, or placeholder icon references are warnings. Warnings require confirmation before deployment.
- Diagnostics for JSON issues should identify the file, line, site ID when available, field/path, and relevant source line.
- Keep validation portable and dependency-free where practical.

## Tests and handoff

- Add or update focused tests for behavior changes. Tests use Python's built-in `unittest`; when permitted, run them with `python -m unittest discover -s tests`.
- Report accurately which checks were run; don't claim tests passed if they weren't executed.
- After code changes, give the user two copyable command blocks for Windows PowerShell when working on Windows (or the correct shell for the current OS): first, `git add` for the relevant files and `git status` on the same line; second, a `git commit -m` command whose message begins with `ADD`, `FIX`, `UPDATE`, or `REMOVE`. Do not create the commit unless asked.
- Do not add co-author trailers, contributor attributions, or similar metadata to suggested or created commits unless the user explicitly asks for them.
- Put every suggested command in a fenced code block.
