#!/usr/bin/env python3
"""Run every SQL and Python fence in the published docs; fail on an error, an
empty result, or output that differs from the documented output.

The docs under catalog/ are the only copy of the queries: this reads them
from the Markdown. SQL runs in DuckDB (with httpfs and spatial), Python in a
subprocess with this interpreter. A fence preceded by ``<!-- no-rows -->``
may return no rows. A Python fence followed by ``<!-- output -->`` and a
``text`` fence must print exactly that text.

    python tests/test_doc_queries.py              # against the published URLs
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
FENCE = re.compile(r"(<!-- no-rows -->\s*)?```(sql|python)\n(.*?)```"
                   r"(?:\s*(?:[^`<]*?\n)?<!-- output -->\s*```text\n(.*?)```)?", re.S)


def docs() -> list[Path]:
    out = [CATALOG / "README.md", CATALOG / "AGENTS.md"]
    for coll in sorted(CATALOG.glob("*/collection.json")):
        out += [coll.parent / "README.md", coll.parent / "AGENTS.md"]
    return [p for p in out if p.exists()]


def run_sql(code: str) -> list:
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;")
    statements = [s.strip() for s in code.split(";") if s.strip()
                  and not all(line.strip().startswith("--") for line in s.strip().splitlines())]
    result = []
    for stmt in statements:
        rel = con.sql(stmt)
        if rel is not None:
            result = rel.fetchall()
            print("    " + repr(result[:3])[:300])
    return result


def run_python(code: str) -> str:
    # The recipes read public HTTPS URLs: a reader's AWS setup must not matter.
    env = {k: v for k, v in os.environ.items() if k != "AWS_PROFILE"}
    env.update(AWS_CONFIG_FILE=os.devnull, AWS_SHARED_CREDENTIALS_FILE=os.devnull,
               AWS_NO_SIGN_REQUEST="YES", GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR")
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env=env, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip().splitlines()[-1] if proc.stderr else "failed")
    print("    " + proc.stdout.strip()[:300])
    return proc.stdout


failures, ran = [], 0
for path in docs():
    text = path.read_text()
    for m in FENCE.finditer(text):
        allow_empty, lang, code, expected = bool(m.group(1)), m.group(2), m.group(3), m.group(4)
        where = f"{path.relative_to(ROOT)} ({lang}, line {text[:m.start()].count(chr(10)) + 1})"
        print(f"run {where}")
        ran += 1
        try:
            if lang == "sql":
                rows = len(run_sql(code))
                out = None
            else:
                out = run_python(code)
                rows = len(out.strip().splitlines())
        except Exception as exc:  # noqa: BLE001 - report every failing fence
            failures.append(f"{where}: {exc}")
            continue
        if rows == 0 and not allow_empty:
            failures.append(f"{where}: returned no rows")
        if expected is not None and (out or "").strip() != expected.strip():
            failures.append(f"{where}: printed {(out or '').strip()[:200]!r}, the docs say "
                            f"{expected.strip()[:200]!r}")

print(f"\n{ran} fence(s) run")
if ran == 0:
    failures.append("no SQL or Python fence found under catalog/")
if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("every documented query ran")
