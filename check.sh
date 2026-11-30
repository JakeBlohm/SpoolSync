#!/usr/bin/env bash
# check.sh - full check before pushing: exit 0 = everything passes.
set -uo pipefail
cd "$(dirname "$0")"
fail=0

echo "== Required files =="
for f in serve.sh requirements.txt spoolsync/app.py site/index.html site/storage.html site/js/storage.js; do
  [[ -f $f ]] || { echo "FAIL: missing $f"; fail=1; }
done
for f in site/*.html; do  # SPEC 16.7: every page's nav links to Storage
  [ "$f" = site/camera.html ] && continue  # SPEC 16.8: bare player page, embedded in the dashboard
  [ "$f" = site/live.html ] && continue    # SPEC 16.8a: full-screen camera, no nav bar on purpose
  [ "$f" = site/preview.html ] && continue # SPEC 19: full-screen 3D G-code preview, no nav bar on purpose
  grep -q 'href="/storage.html" data-nav="storage"' "$f" || { echo "FAIL: $f nav has no Storage link (<a href=\"/storage.html\" data-nav=\"storage\">Storage</a> after the Spools link)"; fail=1; }
done
ls tests/test_*.py >/dev/null 2>&1 || { echo "FAIL: no tests/test_*.py files"; fail=1; }

# Python deps live in .venv (system pip may be externally managed). Reinstall when requirements.txt changes.
PY=python3
if [[ -f requirements.txt ]]; then
  echo "== Python venv (.venv) =="
  if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv >${TMPDIR:-/tmp}/venv.log 2>&1 || { cat ${TMPDIR:-/tmp}/venv.log; echo "FAIL: could not create .venv (is python3-venv installed?)"; fail=1; }
  fi
  if [[ -x .venv/bin/python ]]; then
    PY=.venv/bin/python
    want=$(sha1sum requirements.txt | cut -d' ' -f1)
    if [[ "$(cat .venv/.req_sha 2>/dev/null)" != "$want" ]]; then
      if $PY -m pip install -q -r requirements.txt >${TMPDIR:-/tmp}/pip.log 2>&1; then
        echo "$want" > .venv/.req_sha
      else
        tail -n 30 ${TMPDIR:-/tmp}/pip.log; echo "FAIL: pip install -r requirements.txt"; fail=1
      fi
    fi
  fi
fi

if [[ -f package.json ]]; then
  echo "== npm install / build / test =="
  [[ -d node_modules ]] || npm install --silent >${TMPDIR:-/tmp}/npm.log 2>&1 || { tail -n 30 ${TMPDIR:-/tmp}/npm.log; fail=1; }
  if grep -q '"build"' package.json; then npm run -s build 2>&1 | tail -n 30; [[ ${PIPESTATUS[0]} -eq 0 ]] || fail=1; fi
  if grep -q '"test"' package.json; then npm test -s 2>&1 | tail -n 30; [[ ${PIPESTATUS[0]} -eq 0 ]] || fail=1; fi
fi

if [[ -d tests ]] && ls tests/*.py >/dev/null 2>&1; then
  echo "== Python tests =="
  $PY -m pytest -q tests 2>&1 | tail -n 40
  [[ ${PIPESTATUS[0]} -eq 0 ]] || { echo "FAIL: pytest"; fail=1; }
fi

echo "== Fixture markers (SPEC rule 5) =="
if [[ -d tests/fixtures ]]; then
  while IFS= read -r f; do
    grep -q "INVENTED FIXTURE - replace with real data" "$f" || { echo "FAIL: $f lacks the 'INVENTED FIXTURE - replace with real data' marker"; fail=1; }
  done < <(find tests/fixtures -type f ! -name '*.bin' ! -path 'tests/fixtures/real/*')
fi
if [[ -f spoolsync/demo_data/box_demo.json ]]; then
  grep -q "INVENTED FIXTURE" spoolsync/demo_data/box_demo.json || { echo "FAIL: spoolsync/demo_data/box_demo.json lacks the INVENTED FIXTURE marker"; fail=1; }
fi

echo "== Swap-point seams (SPEC rule 2) =="
src_dirs=(); for d in spoolsync site orca; do [[ -d $d ]] && src_dirs+=("$d"); done
if [[ ${#src_dirs[@]} -gt 0 ]]; then
  bad=$(grep -rnE '\b(7125|4408)\b' "${src_dirs[@]}" --include='*.py' --include='*.js' --include='*.html' 2>/dev/null \
        | grep -vE '^spoolsync/(config\.py|printer/moonraker\.py):')
  [[ -z $bad ]] || { echo "FAIL: Moonraker ports hard-coded outside config.py / printer/moonraker.py:"; echo "$bad"; fail=1; }
  bad=$(grep -rnE '\b(vender|remain_len|material_type|color_value)\b' "${src_dirs[@]}" --include='*.py' --include='*.js' --include='*.html' 2>/dev/null \
        | grep -vE '^spoolsync/box\.py:')
  [[ -z $bad ]] || { echo "FAIL: Moonraker box field names used outside spoolsync/box.py:"; echo "$bad"; fail=1; }
  bad=$(grep -rnE '113, ?51, ?98, ?117|72, ?64, ?67, ?70|q3bu\^t1n|H@CFkRnz' "${src_dirs[@]}" tools --include='*.py' --include='*.js' 2>/dev/null \
        | grep -vE '^spoolsync/tagcodec\.py:')
  [[ -z $bad ]] || { echo "FAIL: CFS AES keys outside spoolsync/tagcodec.py:"; echo "$bad"; fail=1; }
fi

echo "== Android routes built only in ui/Routes.kt =="
if [[ -d android/app/src/main ]]; then
  bad=$(grep -rnE '[nN]avigate\("[a-z]+/' android/app/src/main --include='*.kt')
  [[ -z $bad ]] || { echo "FAIL: hand-written nav route with an argument; use Routes.kt helpers:"; echo "$bad"; fail=1; }
fi

echo "== Orca proxy streams, never buffers (SPEC 14.2) =="
if [[ -f spoolsync/orca_proxy.py ]]; then
  bad=$(grep -nE '\.body\(|\.json\(|\.form\(|\.read\(|aread|\b7125\b' spoolsync/orca_proxy.py)
  [[ -z $bad ]] || { echo "FAIL: spoolsync/orca_proxy.py buffers the body or hard-codes a port:"; echo "$bad"; fail=1; }
fi

if [[ -f android/app/build.gradle.kts ]]; then
  echo "== Android: assembleDebug + unit tests (SPEC 14.4) =="
  if [[ -f tools/android_env.sh ]]; then
    # shellcheck disable=SC1091
    . tools/android_env.sh
    # Contract fixtures: REAL server JSON (demo data, temp DB) for Kotlin tests to decode
    # (android/app/src/test/resources/real_api/*.json, gitignored, regenerated every run).
    mkdir -p android/app/src/test/resources/real_api
    $PY - <<'PYEOF' || { echo "FAIL: could not export real API JSON for the Android contract test"; fail=1; }
import json, os, tempfile, warnings, yaml
warnings.filterwarnings("ignore")
from fastapi.testclient import TestClient
from spoolsync.app import create_app
d = tempfile.mkdtemp()
cfg = {"demo": True, "database": {"path": os.path.join(d, "app.db")},
       "printer": {"adapter": "fake", "poll_seconds": 3600}, "api": {"token": None}}
p = os.path.join(d, "config.yaml"); open(p, "w").write(yaml.dump(cfg))
out = "android/app/src/test/resources/real_api"
with TestClient(create_app(p)) as c:
    spools = c.get("/api/spools").json()
    for name, url in [("spools", "/api/spools"), ("presets", "/api/presets"),
                      ("spool", f"/api/spools/{spools[0]['id']}")]:
        r = c.get(url); r.raise_for_status()
        open(os.path.join(out, name + ".json"), "w").write(r.text)
    r = c.post(f"/api/spools/{spools[0]['id']}/tag-payload", json={"uid": "60EA1221"}); r.raise_for_status()
    open(os.path.join(out, "tag_payload.json"), "w").write(r.text)
PYEOF
    touch ${TMPDIR:-/tmp}/gradle.start
    (cd android && timeout 1200 ./gradlew -q assembleDebug testDebugUnitTest </dev/null) >${TMPDIR:-/tmp}/gradle.log 2>&1
    rc=$?
    if [[ $rc -ne 0 ]]; then
      grep -E "^e: |error:|FAILED|What went wrong|Could not|expected|but was" ${TMPDIR:-/tmp}/gradle.log | head -n 40
      # The correct import (or 'scope member, no import') for every 'Unresolved reference: X'.
      [[ -f tools/kt_hints.py ]] && timeout 120 python3 tools/kt_hints.py ${TMPDIR:-/tmp}/gradle.log
      # Name each failing Kotlin unit test and its assertion message (gradle -q hides them).
      python3 - <<'PYEOF'
import glob, os, xml.etree.ElementTree as ET
start = os.path.getmtime(os.path.join(os.environ.get("TMPDIR", "/tmp"), "gradle.start"))
for f in sorted(glob.glob("android/app/build/test-results/testDebugUnitTest/*.xml")):
    if os.path.getmtime(f) < start:
        continue
    for tc in ET.parse(f).getroot().iter("testcase"):
        for bad in list(tc.findall("failure")) + list(tc.findall("error")):
            msg = (bad.get("message") or (bad.text or "").strip().split("\n")[0])[:300]
            print(f"KOTLIN TEST FAILED: {tc.get('classname')}.{tc.get('name')}: {msg}")
PYEOF
      tail -n 20 ${TMPDIR:-/tmp}/gradle.log; echo "FAIL: gradle assembleDebug testDebugUnitTest (exit $rc)"; fail=1
    fi
    [[ -f android/app/build/outputs/apk/debug/app-debug.apk ]] || { echo "FAIL: no app-debug.apk"; fail=1; }
  else
    echo "SKIP: Android build (no SDK here - run tools/setup_android_sdk.sh; GitHub Actions builds it on push)"
  fi
fi

echo "== Browser check: every page loads with no HTTP or JavaScript errors =="
timeout 150 python3 tools/web_check.py check || fail=1

echo "== Click-through flows (preset save, multi-select) =="
timeout 150 python3 tools/ui_flows.py || fail=1

[[ $fail -eq 0 ]] && echo "CHECK PASSED" || echo "CHECK FAILED"
exit $fail
