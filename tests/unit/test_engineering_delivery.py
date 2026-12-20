from pathlib import Path
from runpy import run_path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/windows/report_engineering_delivery.py"
REPORT = run_path(str(SCRIPT))


def test_acceptance_requires_distinct_real_evidence():
    assess = REPORT["assessed_case"]
    rows = [
        {"kind": "real", "status": "PASS", "proof": "run 1"},
        {"kind": "real", "status": "PASS", "proof": "run 1"},
        {"kind": "simulated", "status": "PASS", "proof": "synthetic run"},
    ]
    assert assess("E01", 2, {"E01": rows})[0] == "NOT_RUN"
    assert assess("E01", 2, {"E01": rows}, "no compatible model") == ("BLOCKED", "no compatible model")
    rows.append({"kind": "real", "status": "PASS", "proof": "run 2"})
    assert assess("E01", 2, {"E01": rows}) == ("PASS", "run 1；run 2")
    rows.append({"kind": "real", "status": "FAIL", "proof": "observed failure"})
    assert assess("E01", 2, {"E01": rows}) == ("FAIL", "observed failure")


@pytest.mark.parametrize(("fail", "blocked", "missing", "package", "expected"), [
    (1, 1, 1, False, 1),
    (0, 1, 0, True, 2),
    (0, 0, 1, True, 2),
    (0, 0, 0, False, 2),
    (0, 0, 0, True, 0),
])
def test_delivery_process_exit_matches_evidence(fail, blocked, missing, package, expected):
    assert REPORT["result_exit"]({"FAIL": fail, "BLOCKED": blocked, "NOT_RUN": missing}, package) == expected
