# Helper tools

Scripts the worker built to help itself. Reviewed by the manager.
- `kt_hints.py`: `python3 tools/kt_hints.py <gradle.log>` -> `KT HINT: X -> import a.b.X` for each Kotlin `Unresolved reference: X` (check.sh runs it automatically when gradle fails).
