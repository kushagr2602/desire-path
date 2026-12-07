"""Everyday questions on a small made-up trail, no AI calls:  python tests/test_trail.py"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desirepath import trail  # noqa: E402

DAY = (datetime.now() - timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0)


def event(kind, text, minutes, end=None):
    t = DAY + timedelta(minutes=minutes)
    return {"ts": t.isoformat(), "_t": t, "kind": kind, "text": text, "site": "x", "path": "/none/" + text,
            **({"end": (t + timedelta(minutes=end)).isoformat()} if end else {})}


def test_a_shared_year_is_not_a_shared_topic():
    evs = [event("search", "budget 2026", 0), event("open", "Budget_2026_v3.xlsx", 4),
           event("search", "parental leave 2026", 60), event("open", "Parental_leave_2026.pdf", 62)]
    found = trail.where_is(evs, "2026 budget")
    assert [f["file"] for f in found] == ["Budget_2026_v3.xlsx"] and found[0]["ended_the_search"]
    assert trail.where_is(evs, "2026")                                # a bare year still finds something


def test_the_file_before_a_meeting():
    evs = [event("open", "Contract_2024.pdf", 10), event("open", "Contract_2026.pdf", 20),
           event("meeting", "Call with landlord", 60, end=30), event("open", "Photos.pdf", 200)]
    found = trail.recall(evs, "contract before the call with my landlord")
    assert found[0]["file"] == "Contract_2026.pdf" and "landlord" in found[0]["reasons"][0]
    assert "Photos.pdf" not in [f["file"] for f in found]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name[5:].replace("_", " "))
