"""Write REAL server JSON (demo data, temp DB) for the Android contract tests
(android/app/src/test/resources/real_api/*.json). Used by check.sh and the GitHub app build."""
import os
import sys
import tempfile
import warnings

import yaml

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi.testclient import TestClient  # noqa: E402

from spoolsync.app import create_app  # noqa: E402

d = tempfile.mkdtemp()
cfg = {"demo": True, "database": {"path": os.path.join(d, "app.db")},
       "printer": {"adapter": "fake", "poll_seconds": 3600}, "api": {"token": None}}
p = os.path.join(d, "config.yaml")
open(p, "w").write(yaml.dump(cfg))
out = "android/app/src/test/resources/real_api"
os.makedirs(out, exist_ok=True)
with TestClient(create_app(p)) as c:
    spools = c.get("/api/spools").json()
    for name, url in [("spools", "/api/spools"), ("presets", "/api/presets"),
                      ("spool", f"/api/spools/{spools[0]['id']}")]:
        r = c.get(url)
        r.raise_for_status()
        open(os.path.join(out, name + ".json"), "w").write(r.text)
    r = c.post(f"/api/spools/{spools[0]['id']}/tag-payload", json={"uid": "60EA1221"})
    r.raise_for_status()
    open(os.path.join(out, "tag_payload.json"), "w").write(r.text)
print("wrote", out)
