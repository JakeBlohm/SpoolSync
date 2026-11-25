#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
PY=.venv/bin/python; [[ -x $PY ]] || PY=python3
exec $PY -m uvicorn spoolsync.app:app --host "${SPOOLSYNC_HOST:-127.0.0.1}" --port 8000 --timeout-graceful-shutdown 5
