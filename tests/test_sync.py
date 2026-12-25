#!/usr/bin/env python3
"""The sync's change detection, offline.

MAP's network calls are replaced by stubs that answer from the current state:

1. unchanged metadata: nothing is downloaded, converted or rebuilt, and the
   run reports no change;
2. a changed CSW hash with an unchanged GeoTIFF: every zip is fetched and
   hashed, nothing is converted or redrawn, and the run reports a change (the
   new metadata is republished);
3. a surface MAP's page no longer links stops the run;
4. a last full check from an earlier quarter: every zip is hashed, the date
   advances, and only the state changes (nothing is rebuilt);
5. the same from ``--zips``: the date does not advance.

Needs a built state (work/state/state.json) and the thumbnails it records.
The real state file and the catalog are never written.
"""
import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_catalog as bc  # noqa: E402
import convert  # noqa: E402
import make_overview  # noqa: E402
import sync  # noqa: E402
import upstream  # noqa: E402

import datetime as dt  # noqa: E402

TODAY = dt.datetime.now(dt.timezone.utc).date().isoformat()
# Tests 1-3 start from a state whose full check is current.
STATE = dict(json.loads(bc.STATE_FILE.read_text()), full_checked=TODAY)
failures = []
calls = {"download": 0}


def boom(*_a, **_k):
    raise AssertionError("must not run")


def run(meta: dict, page: list[str], argv: list[str], state: dict = STATE) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        state_file = tmp / "state.json"
        state_file.write_text(json.dumps(state))
        saved = (sync.SRC, sync.EXTRACT, sync.DATA, bc.STATE_DIR, bc.STATE_FILE, sync.SUMMARY, bc.build, upstream.metadata,
                 upstream.page_resources, upstream.download, convert.convert,
                 make_overview.build, sys.argv)

        def download(resource, src_dir, extract_dir):
            calls["download"] += 1
            sid = next(s["id"] for s in bc.surfaces() if s["resource"] == resource)
            f = tmp / f"{resource}.tif"
            f.write_bytes(b"")
            return dict(STATE["surfaces"][sid]["source"], path=str(f))

        # Never the real work/ folders: the run deletes the zips it read.
        sync.SRC, sync.EXTRACT, sync.DATA = tmp / "src", tmp / "extract", tmp / "data"
        bc.STATE_DIR, bc.STATE_FILE, sync.SUMMARY = tmp, state_file, tmp / "summary.json"
        bc.build = lambda *a, **k: None
        upstream.metadata = lambda res: copy.deepcopy(meta)
        upstream.page_resources = lambda: list(page)
        upstream.download = download
        convert.convert = boom
        make_overview.build = boom
        sys.argv = ["sync.py", *argv]
        try:
            sync.main()
            return dict(json.loads(sync.SUMMARY.read_text()),
                        _state=json.loads(state_file.read_text()))
        finally:
            (sync.SRC, sync.EXTRACT, sync.DATA, bc.STATE_DIR, bc.STATE_FILE, sync.SUMMARY, bc.build, upstream.metadata,
             upstream.page_resources, upstream.download, convert.convert,
             make_overview.build, sys.argv) = saved


resources = [s["resource"] for s in bc.surfaces()]

s1 = run(STATE["metadata"], STATE["page"], [])
if s1["changed"] or calls["download"] or s1["converted"] or s1["redrawn"]:
    failures.append(f"unchanged metadata still did work: {s1}")
else:
    print("ok  unchanged metadata: no download, no rebuild")

meta = copy.deepcopy(STATE["metadata"])
meta[resources[0]]["csw_sha256"] = "0" * 64
s2 = run(meta, STATE["page"], [])
if not s2["changed"] or calls["download"] != len(resources) or s2["converted"] or s2["redrawn"]:
    failures.append(f"a changed record with the same GeoTIFF: {s2}, downloads {calls['download']}")
else:
    print("ok  changed record, same GeoTIFF: all zips hashed, nothing converted")

try:
    run(STATE["metadata"], STATE["page"][1:], [])
    failures.append("a surface missing from MAP's page did not stop the run")
except SystemExit as exc:
    print(f"ok  a surface missing from the page stops the run ({str(exc)[:60]}...)")

calls["download"] = 0
old = dict(STATE, full_checked="2000-01-01")
s4 = run(STATE["metadata"], STATE["page"], [], state=old)
if (s4["changed"] or not s4["state_changed"] or calls["download"] != len(resources)
        or s4["_state"].get("full_checked") != TODAY
        or s4["_state"].get("synced") != STATE.get("synced")):
    failures.append(f"an overdue full check: {s4}, downloads {calls['download']}")
else:
    print("ok  overdue full check: all zips hashed, only the state's date advances")

calls["download"] = 0
with tempfile.TemporaryDirectory() as zips:
    for r in resources:
        (Path(zips) / f"{r}.zip").write_bytes(b"")
    real_extract = upstream.extract
    upstream.extract = lambda path, _dir: dict(
        STATE["surfaces"][next(s["id"] for s in bc.surfaces()
                               if s["resource"] == Path(path).stem)]["source"],
        path=str(path))
    try:
        s5 = run(STATE["metadata"], STATE["page"], ["--zips", zips], state=old)
    finally:
        upstream.extract = real_extract
if s5["_state"].get("full_checked") != "2000-01-01" or calls["download"]:
    failures.append(f"a --zips run completed a full check: {s5['_state'].get('full_checked')}")
else:
    print("ok  a run from --zips leaves the full check due")

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("OK: change detection")
