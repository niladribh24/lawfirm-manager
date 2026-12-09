"""Collects a one-line result per test of tests/test_db.py (Pass / Fail / Not implemented + the actual
message) and writes tests/test_db_results.md at the end of the run.

A test records its observation with  request.node.user_properties.append(("note", "..."))  and a feature
that does not exist in the code is reported with  pytest.skip("Not implemented: ...").
"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

_rows: dict[str, dict] = {}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    m = re.match(r"test_(T\d+)_", item.name)
    if not m:
        return
    tid = m.group(1)
    notes = [v for k, v in item.user_properties if k == "note"]
    row = _rows.setdefault(tid, {"result": None, "notes": [], "name": item.name})
    if rep.when == "setup" and rep.skipped or rep.when == "call":
        if rep.skipped:
            reason = rep.longrepr[2] if isinstance(rep.longrepr, tuple) else str(rep.longrepr)
            reason = reason.removeprefix("Skipped: ")
            row["result"] = "Not implemented" if reason.startswith("Not implemented") else "Skipped"
            row["notes"] = notes + [reason]
        elif rep.passed:
            row["result"] = "Pass"
            row["notes"] = notes
        else:
            row["result"] = "Fail"
            msg = str(rep.longrepr.reprcrash.message) if hasattr(rep.longrepr, "reprcrash") else str(rep.longrepr)
            row["notes"] = notes + [msg.splitlines()[0][:400]]
    elif rep.failed:
        row["result"] = "Error"
        row["notes"] = notes + [str(rep.longrepr).splitlines()[-1][:400]]


def _schema() -> str:
    import dbtools
    files = sorted(f.name[:2] for f in (dbtools.ROOT / "db").glob("0*.sql"))
    span = f"db/{files[0]}..{files[-1]}"
    try:
        return span if dbtools.pgvector_available() else f"{span}; db/08 skipped: pgvector is not installed"
    except Exception:
        return span


def pytest_terminal_summary(terminalreporter):
    if not _rows:
        return
    lines = ["# Database test results (Table 6.3)", "",
             f"`pytest tests/test_db.py` on {datetime.now():%Y-%m-%d %H:%M}, against the throwaway database "
             f"`legal_cms_test` (schema {_schema()} + the synthetic seed; see tests/dbtools.py).", "",
             "| ID | Result | Observed |", "|---|---|---|"]
    for tid in sorted(_rows, key=lambda t: int(t[1:])):
        r = _rows[tid]
        obs = " / ".join(n.replace("|", "\\|").replace("\n", " ") for n in r["notes"])
        lines.append(f"| {tid} | {r['result']} | {obs} |")
    text = "\n".join(lines) + "\n"
    (Path(__file__).resolve().parent / "test_db_results.md").write_text(text, encoding="utf-8", newline="\n")
    terminalreporter.write_sep("=", "Table 6.3 (also written to tests/test_db_results.md)")
    terminalreporter.write_line(text)
