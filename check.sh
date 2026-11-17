#!/usr/bin/env bash
# check.sh (web) - exit 0 = milestone passes. Claude may extend this during planning.
set -uo pipefail
cd "$(dirname "$0")"
fail=0

if [[ -f package.json ]]; then
  echo "== npm install / build / test =="
  [[ -d node_modules ]] || npm install --silent >/tmp/npm.log 2>&1 || { tail -n 30 /tmp/npm.log; fail=1; }
  if grep -q '"build"' package.json; then npm run -s build 2>&1 | tail -n 30; [[ ${PIPESTATUS[0]} -eq 0 ]] || fail=1; fi
  if grep -q '"test"' package.json; then npm test -s 2>&1 | tail -n 30; [[ ${PIPESTATUS[0]} -eq 0 ]] || fail=1; fi
fi

if [[ -d tests ]] && ls tests/*.py >/dev/null 2>&1; then
  echo "== Python tests =="
  python3 -m pytest -q tests 2>&1 | tail -n 30
  [[ ${PIPESTATUS[0]} -eq 0 ]] || fail=1
fi

echo "== Browser check: every page loads with no HTTP or JavaScript errors =="
timeout 150 python3 ocd/web_check.py check || fail=1

[[ $fail -eq 0 ]] && echo "CHECK PASSED" || echo "CHECK FAILED"
exit $fail
